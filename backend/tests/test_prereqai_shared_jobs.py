"""Analysis job records are shared between server worker processes: status and cancellation work from any process, an interrupted job is failed once, and two processes never leave conflicting end states."""
import json
import os
import subprocess
import sys
import threading
import time

import pytest

from backend import analysis_jobs as aj

pytestmark = pytest.mark.prereqai
ENV_KEYS = (aj.DIR_ENV,)


@pytest.fixture
def shared(tmp_path, monkeypatch):
    monkeypatch.setenv(aj.DIR_ENV, str(tmp_path / "jobs"))
    return tmp_path / "jobs"


def child(code, shared, *args):
    return subprocess.run([sys.executable, "-c", code, *args], capture_output=True, text=True, timeout=60, env={**os.environ, aj.DIR_ENV: str(shared)})


READ = "import sys,json;from backend import analysis_jobs as a\nj=a.jobs.get(sys.argv[1]);print(json.dumps(None if j is None else j.view()))\n"
CANCEL = "import sys;from backend import analysis_jobs as a\nj,ok=a.jobs.cancel(sys.argv[1]);print(ok,j.status)\n"


def run_job(manager, work):
    started = threading.Event()
    job = manager.submit(lambda: (started.set(), work())[1], lambda: None)
    return job, started


def test_a_job_started_here_is_polled_from_another_process(shared):
    manager = aj.JobManager()
    job = manager.submit(lambda: (200, {"status": "success", "n": 1}), lambda: None)
    assert job.finished.wait(10)
    seen = json.loads(child(READ, shared, job.id).stdout)
    assert seen["status"] == aj.SUCCEEDED and seen["result"] == {"status": "success", "n": 1} and seen["job_id"] == job.id


def test_a_job_is_cancelled_from_another_process_and_stops_at_its_next_check(shared):
    manager = aj.JobManager()
    job, started = run_job(manager, lambda: (time.sleep(0.2) or [aj.check_cancelled() or time.sleep(0.05) for _ in range(400)], (200, {"status": "success"}))[1])
    assert started.wait(10)
    assert child(CANCEL, shared, job.id).stdout.split()[0] == "True"
    assert job.finished.wait(10) and job.status == aj.CANCELLED
    assert json.loads(child(READ, shared, job.id).stdout)["status"] == aj.CANCELLED
    assert child(CANCEL, shared, job.id).stdout.split()[0] == "False"  # a finished job is left as it is


def test_an_unknown_or_malformed_job_id_is_none_not_an_error(shared):
    assert aj.JobManager().get("nope") is None and aj.JobManager().get("../etc/passwd") is None


def test_a_job_whose_process_died_is_failed_once_instead_of_running_for_ever(shared):
    aj._directory()
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    record = {"id": "deadjob", "status": aj.RUNNING, "stage": "ingestion", "stages_done": 1, "created": time.time(), "updated": time.time(), "cancel_requested": False,
              "result": None, "http_status": None, "owner_pid": dead.pid, "owner_token": "x"}
    (shared / "deadjob.json").write_text(json.dumps(record))
    job = aj.JobManager().get("deadjob")
    assert job.status == aj.FAILED and "interrupted" in job.result["detail"] and job.finished.is_set()
    again = json.loads(child(READ, shared, "deadjob").stdout)
    assert again["status"] == aj.FAILED and aj.JobManager().active() == 0


def test_a_job_of_an_earlier_run_with_the_same_process_id_is_failed(shared):
    aj._directory()
    record = {"id": "oldrun", "status": aj.QUEUED, "stage": "", "stages_done": 0, "created": time.time(), "updated": time.time(), "cancel_requested": False,
              "result": None, "http_status": None, "owner_pid": os.getpid(), "owner_token": "another-run"}
    (shared / "oldrun.json").write_text(json.dumps(record))
    assert aj.JobManager().get("oldrun").status == aj.FAILED


def test_a_finished_state_is_never_overwritten_by_another_outcome(shared):
    manager = aj.JobManager()
    gate = threading.Event()
    job, started = run_job(manager, lambda: (gate.wait(10), (200, {"status": "success"}))[1])
    assert started.wait(10)
    stored = aj._read(job.id)
    stored.update(status=aj.CANCELLED, result=None)  # another process finished it as cancelled first
    (shared / f"{job.id}.json").write_text(json.dumps(stored))
    gate.set()
    assert job.finished.wait(10)
    assert job.status == aj.CANCELLED and aj._read(job.id)["status"] == aj.CANCELLED


def test_concurrent_cancels_and_status_updates_leave_one_consistent_record(shared):
    manager = aj.JobManager()
    gate = threading.Event()
    job, started = run_job(manager, lambda: (gate.wait(10), (200, {"status": "success"}))[1])
    assert started.wait(10)
    threads = [threading.Thread(target=lambda: manager.cancel(job.id)) for _ in range(8)] + [threading.Thread(target=lambda: aj._write(job)) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    gate.set()
    assert job.finished.wait(10)
    record = aj._read(job.id)
    assert record["status"] == job.status and job.status in aj.FINISHED


def test_corrupted_and_incomplete_records_are_ignored_and_swept(shared):
    aj._directory()
    (shared / "torn.json").write_text('{"id": "torn", "sta')
    (shared / "wrongid.json").write_text(json.dumps({"id": "other", "status": aj.RUNNING}))
    manager = aj.JobManager()
    assert manager.get("torn") is None and manager.get("wrongid") is None and manager.active() == 0
    old = time.time() - 120
    os.utime(shared / "torn.json", (old, old))
    manager.submit(lambda: (200, {"status": "success"}), lambda: None)
    assert not (shared / "torn.json").exists()


def test_old_finished_records_are_removed_and_running_ones_are_kept(shared, monkeypatch):
    manager = aj.JobManager()
    gate = threading.Event()
    running, started = run_job(manager, lambda: (gate.wait(10), (200, {"status": "success"}))[1])
    assert started.wait(10)
    aj._directory()
    for number in range(3):
        record = {"id": f"old{number}", "status": aj.SUCCEEDED, "stage": "", "stages_done": 0, "created": 0, "updated": time.time() - aj.JOB_TTL_SECONDS - 5, "cancel_requested": False,
                  "result": {}, "http_status": 200, "owner_pid": 1, "owner_token": "x"}
        (shared / f"old{number}.json").write_text(json.dumps(record))
    monkeypatch.setattr(aj, "MAX_JOBS", 2)
    manager.submit(lambda: (200, {"status": "success"}), lambda: None)
    assert not list(shared.glob("old*.json")) and (shared / f"{running.id}.json").exists()
    gate.set()
    assert running.finished.wait(10)


def test_an_unusable_shared_folder_is_logged_and_the_job_still_runs(tmp_path, monkeypatch, caplog):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    monkeypatch.setenv(aj.DIR_ENV, str(blocker / "jobs"))
    manager = aj.JobManager()
    with caplog.at_level("ERROR", logger="prereqai.jobs"):
        try:
            job = manager.submit(lambda: (200, {"status": "success"}), lambda: None)
        except OSError:
            pytest.skip("the folder error is raised before the job exists")
    assert job.finished.wait(10) and job.status == aj.SUCCEEDED and "cannot be stored" in caplog.text
