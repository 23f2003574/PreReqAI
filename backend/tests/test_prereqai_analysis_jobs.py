import tempfile
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import analysis_jobs, analysis_slots
from backend.api import prerequisite_routes
from backend.main import app
from backend.session import session_manager

pytestmark = pytest.mark.prereqai
SAMPLE = Path("examples/prerequisites/sample-paper.pdf")
client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
ASYNC = {"Prefer": "respond-async"}


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("PREREQAI_SLOTS_DIR", str(tmp_path / "slots"))
    monkeypatch.setenv("PREREQAI_MAX_CONCURRENT_ANALYSES", "2")
    monkeypatch.setenv("PREREQAI_CACHE_DIR", str(tmp_path / "cache"))
    session_manager.sessions.clear()
    analysis_jobs.jobs.clear()
    yield
    for job in list(analysis_jobs.jobs._jobs.values()):  # nothing may keep a thread or a slot after a test
        job.cancel_requested.set()
        job.finished.wait(10)
    assert analysis_slots.active() == 0 and not analysis_slots._held
    session_manager.sessions.clear()


def _submit(headers=ASYNC, **data):
    return client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", SAMPLE.read_bytes(), "application/pdf")}, headers=headers, data=data)


def _wait(job_id, states=analysis_jobs.FINISHED, seconds=60):
    deadline = time.time() + seconds
    while time.time() < deadline:
        body = client.get(f"/api/prerequisites/jobs/{job_id}").json()
        if body["status"] in states:
            return body
        time.sleep(0.05)
    raise AssertionError("the job did not reach " + str(states))


def _staged_files():
    return {p.name for p in Path(tempfile.gettempdir()).glob("*.upload")}


def test_submitting_returns_202_at_once_with_a_job_id_and_the_job_succeeds_with_the_synchronous_body():
    reply = _submit()
    assert reply.status_code == 202 and reply.json()["status"] == "accepted" and reply.headers["Location"] == reply.json()["status_url"]
    job = _wait(reply.json()["job_id"])
    assert job["status"] == "succeeded" and job["result"]["status"] == "success" and job["result"]["session_id"] and job["result_http_status"] == 200
    assert job["stages_done"] > 5 and job["stage"]
    sync = _submit(headers={})
    assert sync.status_code == 200 and sync.json()["status"] == "success" and "job_id" not in sync.json()  # the synchronous call is unchanged


def test_the_form_field_async_works_like_the_prefer_header():
    reply = _submit(headers={}, **{"async": "true"})
    assert reply.status_code == 202 and _wait(reply.json()["job_id"])["status"] == "succeeded"


def test_a_slow_analysis_does_not_hold_the_submission_open_and_status_moves_from_running_to_succeeded(monkeypatch):
    gate, entered = threading.Event(), threading.Event()
    real = prerequisite_routes._analyze_upload

    def slow(paper, *args, **kwargs):
        entered.set()
        gate.wait(30)
        return real(paper, *args, **kwargs)

    monkeypatch.setattr(prerequisite_routes, "_analyze_upload", slow)
    started = time.time()
    reply = _submit()
    assert reply.status_code == 202 and time.time() - started < 5
    entered.wait(10)
    assert client.get(f"/api/prerequisites/jobs/{reply.json()['job_id']}").json()["status"] == "running" and analysis_slots.active() == 1
    gate.set()
    assert _wait(reply.json()["job_id"])["status"] == "succeeded"
    assert analysis_slots.active() == 0


def test_cancelling_stops_the_job_at_the_next_stage_frees_the_slot_and_deletes_the_staged_upload(monkeypatch):
    entered = threading.Event()

    def stages(paper, *args, **kwargs):
        entered.set()
        for number in range(1000):  # stands for the pipeline: one report per stage until cancelled
            analysis_jobs.report_stage(f"stage_{number}")
            time.sleep(0.02)
        return {"status": "success"}

    monkeypatch.setattr(prerequisite_routes, "_analyze_upload", stages)
    before = _staged_files()
    reply = _submit()
    entered.wait(10)
    job_id = reply.json()["job_id"]
    cancel = client.delete(f"/api/prerequisites/jobs/{job_id}")
    assert cancel.status_code == 202 and cancel.json()["cancel_requested"] is True
    job = _wait(job_id)
    assert job["status"] == "cancelled" and "result" not in job
    assert analysis_slots.active() == 0 and _staged_files() == before
    assert client.delete(f"/api/prerequisites/jobs/{job_id}").status_code == 409  # already finished


def test_a_failing_analysis_is_reported_frees_its_slot_and_a_retry_succeeds(monkeypatch):
    real = prerequisite_routes._analyze_upload
    calls = []

    def broken(paper, *args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("boom")
        return real(paper, *args, **kwargs)

    monkeypatch.setattr(prerequisite_routes, "_analyze_upload", broken)
    first = _wait(_submit().json()["job_id"])
    assert first["status"] == "failed" and first["result_http_status"] == 500 and "RuntimeError" in first["result"]["detail"] and "boom" not in str(first)
    assert analysis_slots.active() == 0
    assert _wait(_submit().json()["job_id"])["status"] == "succeeded"


def test_a_refused_paper_is_a_failed_job_with_the_same_body_as_the_synchronous_refusal():
    reply = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", b"not a pdf", "application/pdf")}, headers=ASYNC)
    sync = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", b"not a pdf", "application/pdf")})
    job = _wait(reply.json()["job_id"]) if reply.status_code == 202 else None
    assert sync.status_code >= 400 and (job is None or (job["status"] == "failed" and job["result_http_status"] == sync.status_code and job["result"]["status"] == sync.json()["status"]))


def test_concurrent_jobs_share_the_slot_limit_and_a_full_server_still_answers_503(monkeypatch):
    monkeypatch.setenv("PREREQAI_MAX_CONCURRENT_ANALYSES", "2")
    gate = threading.Event()
    real = prerequisite_routes._analyze_upload
    monkeypatch.setattr(prerequisite_routes, "_analyze_upload", lambda *a, **k: (gate.wait(30), real(*a, **k))[1])
    first, second = _submit(), _submit()
    assert first.status_code == second.status_code == 202 and first.json()["job_id"] != second.json()["job_id"]
    deadline = time.time() + 10
    while analysis_slots.active() < 2 and time.time() < deadline:
        time.sleep(0.02)
    third = _submit()
    assert third.status_code == 503 and "Retry-After" in third.headers
    gate.set()
    assert {_wait(first.json()["job_id"])["status"], _wait(second.json()["job_id"])["status"]} == {"succeeded"}
    assert _submit().status_code == 202  # the slots came back


def test_unknown_jobs_and_old_finished_jobs():
    assert client.get("/api/prerequisites/jobs/nope").status_code == 404 and client.delete("/api/prerequisites/jobs/nope").status_code == 404
    manager = analysis_jobs.JobManager()
    job = manager.submit(lambda: (200, {"status": "success"}), lambda: None)
    job.finished.wait(5)
    job.updated -= analysis_jobs.JOB_TTL_SECONDS + 1
    manager.submit(lambda: (200, {"status": "success"}), lambda: None).finished.wait(5)
    assert manager.get(job.id) is None


def test_the_cleanup_runs_exactly_once_whatever_happens_to_the_work():
    manager = analysis_jobs.JobManager()
    ran = []
    for work in (lambda: (200, {"status": "success"}), lambda: (_ for _ in ()).throw(ValueError("x")), lambda: (_ for _ in ()).throw(analysis_jobs.JobCancelled())):
        job = manager.submit(work, lambda: ran.append(1))
        job.finished.wait(5)
    assert len(ran) == 3
