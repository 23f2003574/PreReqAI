"""Cancelling an analysis job must stop its running PDF worker (and the worker's children), the OCR and the table extraction, release its slot exactly once and be safe to repeat."""
import os
import sys
import threading
import time
from pathlib import Path

import fitz
import pytest

from backend import analysis_jobs, analysis_slots
from backend.ingestion import isolated_parse
from backend.ingestion.pdf_ingestion_engine import PDFIngestionEngine
from backend.parsing.table_extractor import TableExtractor

pytestmark = pytest.mark.prereqai
SAMPLE = Path(__file__).resolve().parents[2] / "examples" / "prerequisites" / "sample-paper.pdf"
STALL = "import subprocess,sys,time; c=subprocess.Popen(['sleep','60']); open(sys.argv[1],'w').write(str(c.pid)); time.sleep(60)"


def gone(pid):
    """Whether a process no longer runs (a zombie, which a PID 1 that does not reap leaves behind, is no longer running)."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z"
    except OSError:
        return True


def wait_until(condition, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def slots(tmp_path, monkeypatch):
    monkeypatch.setenv(analysis_slots.DIR_ENV, str(tmp_path / "slots"))
    monkeypatch.setenv(analysis_slots.SLOTS_ENV, "2")
    yield
    while analysis_slots.active():
        analysis_slots.release()


def submit(manager, work):
    assert analysis_slots.try_acquire()
    released = []
    job = manager.submit(work, lambda: (released.append(1), analysis_slots.release()))
    return job, released


def test_cancelling_a_stalled_worker_ends_the_job_quickly_and_leaves_no_child(tmp_path, slots):
    marker = tmp_path / "child.pid"
    manager = analysis_jobs.JobManager()
    job, released = submit(manager, lambda: isolated_parse.run_worker(SAMPLE, command=[sys.executable, "-c", STALL, str(marker)], seconds=60))
    assert wait_until(marker.exists, 10) and job.status == analysis_jobs.RUNNING
    child = int(marker.read_text())
    started = time.monotonic()
    manager.cancel(job.id)
    assert job.finished.wait(3), "the job did not end within 3 seconds of the cancel"
    assert time.monotonic() - started < 3 and job.status == analysis_jobs.CANCELLED and job.result is None
    assert wait_until(lambda: gone(child), 3), "the worker's child is still running"
    assert released == [1] and analysis_slots.active() == 0  # the slot went back exactly once


def test_cancelling_twice_and_after_the_end_is_safe(tmp_path, slots):
    marker = tmp_path / "child.pid"
    manager = analysis_jobs.JobManager()
    job, released = submit(manager, lambda: isolated_parse.run_worker(SAMPLE, command=[sys.executable, "-c", STALL, str(marker)], seconds=60))
    assert wait_until(marker.exists, 10)
    assert manager.cancel(job.id) == (job, True)
    manager.cancel(job.id)
    assert job.finished.wait(3)
    assert manager.cancel(job.id) == (job, False) and job.status == analysis_jobs.CANCELLED and released == [1]


def test_a_timeout_is_still_a_timeout_and_the_worker_is_killed(tmp_path):
    marker = tmp_path / "child.pid"
    with pytest.raises(isolated_parse.PdfGuardError) as info:
        isolated_parse.run_worker(SAMPLE, command=[sys.executable, "-c", STALL, str(marker)], seconds=1)
    assert info.value.kind == "timeout" and wait_until(lambda: gone(int(marker.read_text())), 3)


def test_a_cancel_before_the_worker_starts_never_starts_it(tmp_path):
    marker = tmp_path / "child.pid"
    job = analysis_jobs.Job()
    job.cancel_requested.set()
    token = analysis_jobs._current.set(job)
    try:
        with pytest.raises(analysis_jobs.JobCancelled):
            isolated_parse.run_worker(SAMPLE, command=[sys.executable, "-c", STALL, str(marker)], seconds=30)
    finally:
        analysis_jobs._current.reset(token)
    assert wait_until(lambda: not marker.exists() or gone(int(marker.read_text())), 3)


def cancelled_job():
    job = analysis_jobs.Job()
    job.cancel_requested.set()
    return job


def test_a_cancelled_job_leaves_the_ocr_between_two_pages(tmp_path):
    path = tmp_path / "scan.pdf"
    document = fitz.open()
    for _ in range(3):
        page = document.new_page()
        pixmap = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 40, 40), False)
        pixmap.set_rect(pixmap.irect, (200, 200, 200))
        page.insert_image(page.rect, pixmap=pixmap)
    document.save(path)
    recognised = []
    engine = PDFIngestionEngine(ocr=lambda page: recognised.append(1) or "recognised text of a scanned page")
    token = analysis_jobs._current.set(cancelled_job())
    try:
        with pytest.raises(analysis_jobs.JobCancelled):
            engine.ingest(str(path))
    finally:
        analysis_jobs._current.reset(token)
    assert recognised == []  # not even the first scan was recognised


def test_a_cancelled_job_leaves_the_table_extraction(tmp_path):
    token = analysis_jobs._current.set(cancelled_job())
    try:
        with pytest.raises(analysis_jobs.JobCancelled):
            TableExtractor._tables_of_pages(str(SAMPLE), None)
    finally:
        analysis_jobs._current.reset(token)


def slow_pages(path, pages):  # module level, so the pool can send it to its processes
    time.sleep(30)


def test_a_cancel_in_the_parallel_table_pool_terminates_it(monkeypatch):
    from backend.parsing import table_extractor

    monkeypatch.setattr(TableExtractor, "_workers", classmethod(lambda cls, pages: 2))
    monkeypatch.setattr(table_extractor, "_tables_in", slow_pages)
    job = analysis_jobs.Job()
    threading.Timer(0.5, job.cancel_requested.set).start()
    token = analysis_jobs._current.set(job)
    started = time.monotonic()
    try:
        with pytest.raises(analysis_jobs.JobCancelled):
            TableExtractor._tables_of_pages(str(SAMPLE), [1, 2, 3, 4])
    finally:
        analysis_jobs._current.reset(token)
    assert time.monotonic() - started < 5


def test_a_caller_that_is_not_a_job_is_never_cancelled():
    assert analysis_jobs.cancel_requested() is False
    analysis_jobs.check_cancelled()
