"""GET /api/me/export and DELETE /api/me/data: a learner exports and erases their own data only."""
import json
import time
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from backend import account_data
from backend.main import app

pytestmark = pytest.mark.prereqai
ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "examples" / "prerequisites" / "sample-paper.pdf"
A, B = {"Authorization": "Bearer alice-token-0001"}, {"Authorization": "Bearer bobby-token-0002"}


@pytest.fixture
def server(tmp_path, monkeypatch):
    for name in ("PREREQAI_API_TOKEN", "PREREQAI_API_TOKEN_NEXT", "PREREQAI_REQUIRE_AUTH"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PREREQAI_API_TOKENS", "alice:alice-token-0001,bob:bobby-token-0002")
    for name, folder in (("PREREQAI_SESSION_DIR", "s"), ("PREREQAI_PROFILE_DIR", "p"), ("PREREQAI_ANALYSIS_CACHE_DIR", "c"), ("PREREQAI_JOBS_DIR", "j"), ("PREREQAI_AUTH_DIR", "a"), ("PREREQAI_SLOTS_DIR", "sl")):
        monkeypatch.setenv(name, str(tmp_path / folder))
    (tmp_path / "p").mkdir(mode=0o700)
    from backend.session import session_manager

    session_manager.sessions.clear()  # the manager is shared by the whole test process: start each case without the previous case's learners in memory
    return TestClient(app, base_url="http://127.0.0.1:8000")


def populate(client, headers, concept):
    with open(SAMPLE, "rb") as handle:
        session = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}, headers=headers).json()["session_id"]
    assert client.patch("/api/profiles/main", json={"add_known": ["Calculus"]}, headers=headers).status_code == 200
    assert client.post("/api/custom-concepts", json={"name": concept, "aliases": [], "definition": "x"}, headers=headers).status_code == 200
    return session


def files(tmp_path):
    return sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*") if p.is_file())


def test_an_export_holds_only_the_callers_data_and_no_paths(server, tmp_path):
    session = populate(server, A, "Rolling buffer cache")
    populate(server, B, "Window attention sink")
    body = server.get("/api/me/export", headers=A).json()
    assert body["status"] == "success" and body["format"] == "prereqai-learner-export" and body["truncated"] == []
    names = [p["name"] for p in body["profiles"]]
    assert "main" in names and "custom_concepts" not in names and next(p for p in body["profiles"] if p["name"] == "main")["known"] == ["Calculus"]
    assert session in json.dumps(body["sessions"]) and "Rolling buffer cache" in json.dumps(body["custom_concepts"]) and "Window attention" not in json.dumps(body)
    assert str(tmp_path) not in json.dumps(body) and "p-" not in json.dumps(body)


def test_an_export_without_data_is_empty_and_needs_no_confirmation(server):
    body = server.get("/api/me/export", headers=A).json()
    assert body["profiles"] == [] and body["sessions"] == [] and body["custom_concepts"] == []


def test_erasure_without_confirmation_is_refused_and_removes_nothing(server, tmp_path):
    populate(server, A, "Rolling buffer cache")
    before = files(tmp_path)
    assert server.delete("/api/me/data", headers=A).status_code == 422 and server.delete("/api/me/data?confirm=false", headers=A).status_code == 422
    assert files(tmp_path) == before


def test_erasure_removes_the_callers_data_and_nothing_of_anothers(server, tmp_path):
    session = populate(server, A, "Rolling buffer cache")
    bob_session = populate(server, B, "Window attention sink")
    bob_before = [f for f in files(tmp_path) if True]
    removed = server.delete("/api/me/data?confirm=true", headers=A).json()["removed"]
    assert removed["sessions"] >= 1 and removed["profiles"] >= 1 and removed["custom_concepts"] == 1 and removed["cache_entries"] >= 1
    assert server.get(f"/api/session/{session}", headers=A).status_code == 404 and server.get("/api/profiles", headers=A).json()["profiles"] == []
    assert server.get("/api/custom-concepts", headers=A).json()["concepts"] == []
    assert server.get(f"/api/session/{bob_session}", headers=B).status_code == 200 and server.get("/api/profiles/main", headers=B).status_code == 200
    assert "Window attention sink" in json.dumps(server.get("/api/custom-concepts", headers=B).json())
    from backend import principal

    alice = f"p-{principal.principal_id('alice')}"
    assert not [f for f in files(tmp_path) if alice in f], "files of the erased learner remain"
    assert [f for f in bob_before if principal.principal_id("bob") in f] and all(f in files(tmp_path) for f in bob_before if principal.principal_id("bob") in f)


def test_erasure_is_idempotent(server):
    populate(server, A, "Rolling buffer cache")
    first = server.delete("/api/me/data?confirm=true", headers=A)
    second = server.delete("/api/me/data?confirm=true", headers=A)
    assert first.status_code == 200 and second.status_code == 200 and set(second.json()["removed"].values()) == {0}


def test_erasure_removes_the_learners_jobs_and_leaves_anothers(server, tmp_path):
    with open(SAMPLE, "rb") as handle:
        job = server.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}, headers={**A, "Prefer": "respond-async"}).json()["job_id"]
    with open(SAMPLE, "rb") as handle:
        other = server.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}, headers={**B, "Prefer": "respond-async"}).json()["job_id"]
    deadline = time.time() + 60
    while time.time() < deadline and any(server.get(f"/api/prerequisites/jobs/{j}", headers=h).json()["status"] in ("queued", "running") for j, h in ((job, A), (other, B))):
        time.sleep(0.2)
    assert server.delete("/api/me/data?confirm=true", headers=A).json()["removed"]["jobs"] == 1
    assert server.get(f"/api/prerequisites/jobs/{job}", headers=A).status_code == 404 and server.get(f"/api/prerequisites/jobs/{other}", headers=B).status_code == 200


def test_authentication_is_required_when_tokens_are_configured(server):
    assert server.get("/api/me/export").status_code == 401 and server.delete("/api/me/data?confirm=true").status_code == 401


def test_the_export_is_bounded_and_names_what_it_cut(server, monkeypatch):
    populate(server, A, "Rolling buffer cache")
    monkeypatch.setattr(account_data, "EXPORT_MAX_BYTES", 150)
    body = server.get("/api/me/export", headers=A).json()
    assert "sessions" in body["truncated"] and body["sessions"] == [] and len(json.dumps(body)) < 4000 and body["custom_concepts"] == []


def test_legacy_single_user_mode_exports_and_erases_its_own_folder_only(tmp_path, monkeypatch):
    for name in ("PREREQAI_API_TOKEN", "PREREQAI_API_TOKENS", "PREREQAI_REQUIRE_AUTH"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path / "p"))
    (tmp_path / "p").mkdir(mode=0o700)
    (tmp_path / "p" / "p-0123456789abcdef01234567").mkdir()
    (tmp_path / "p" / "p-0123456789abcdef01234567" / "other.json").write_text("{}")  # a named learner's folder
    client = TestClient(app, base_url="http://127.0.0.1:8000")
    assert client.patch("/api/profiles/me", json={"add_known": ["Calculus"]}).status_code == 200
    assert [p["name"] for p in client.get("/api/me/export").json()["profiles"]] == ["me"]
    assert client.delete("/api/me/data?confirm=true").json()["removed"]["profiles"] == 1
    assert (tmp_path / "p" / "p-0123456789abcdef01234567" / "other.json").exists()


def _consent(server, headers, name="default", **body):
    server.patch(f"/api/profiles/{name}", json={"add_known": []}, headers=headers)
    return server.put(f"/api/profiles/{name}/consent", json={"statement": "I agree to research use of my answers", **body}, headers=headers)


def test_the_export_holds_the_callers_consent_records_and_not_anothers(server):
    assert _consent(server, A, expires_days=30).status_code == 200
    assert _consent(server, B, name="bobprofile").status_code == 200
    mine = server.get("/api/me/export", headers=A).json()["consents"]
    assert [(c["learner"], c["state"]) for c in mine] == [("default", "granted")]
    assert mine[0]["statement"].startswith("I agree") and mine[0]["expires_at"] and mine[0]["purpose"]
    assert "bobprofile" not in json.dumps(mine)


def test_revoked_consent_stays_in_the_export_with_its_state(server):
    _consent(server, A)
    assert server.delete("/api/profiles/default/consent", headers=A).status_code == 200
    mine = server.get("/api/me/export", headers=A).json()["consents"]
    assert mine[0]["state"] == "revoked" and mine[0]["revoked_at"]


def test_a_full_export_budget_names_the_consents_as_truncated(server, monkeypatch):
    _consent(server, A)
    monkeypatch.setattr(account_data, "EXPORT_MAX_BYTES", 1)
    body = server.get("/api/me/export", headers=A).json()
    assert "consents" in body["truncated"] and body["consents"] == []


@pytest.mark.parametrize("method,path,body", [
    ("put", "/api/profiles/default/consent", {"statement": "I agree to research use of my answers", "expires_in_days": 30}),
    ("patch", "/api/profiles/default", {"known": ["Attention"]}),
    ("post", "/api/review/answer", {"question_id": "Attention:1", "bogus": 1}),
    ("post", "/api/curriculum", {"session_ids": [], "extra": True}),
    ("post", "/api/custom-concepts", {"name": "Zeta Thing", "typo": 1}),
])
def test_an_unknown_request_field_is_a_422_that_names_it(server, method, path, body):
    server.patch("/api/profiles/default", json={"add_known": []}, headers=A)
    response = getattr(server, method)(path, json=body, headers=A)
    assert response.status_code == 422, response.text
    assert any(key in response.json()["detail"] for key in ("expires_in_days", "known", "bogus", "extra", "typo"))


def test_a_valid_consent_request_still_stores_its_expiry(server):
    assert _consent(server, A, expires_days=5).json()["expires_at"]


def test_every_request_model_forbids_extra_fields():
    import importlib
    import inspect

    from backend.api.workflow_result import StrictRequest

    found = 0
    for name in ("profile", "review", "session", "custom_concept", "curriculum"):
        module = importlib.import_module(f"backend.api.{name}_routes")
        for _, cls in inspect.getmembers(module, inspect.isclass):
            if cls.__module__ == module.__name__ and hasattr(cls, "model_config"):
                assert issubclass(cls, StrictRequest), cls
                found += 1
    assert found >= 14


def test_the_export_holds_each_sessions_answers_and_choices_not_only_a_count(server):
    """GET /api/me/export used to carry, per session, only a summary with the number of quiz attempts: the answers, the claimed and studied concepts, the plan start, adaptive-plan overrides and
    confirmation and the dismissed suggestions stayed in the session file. session_records now carries them (schema_version 2)."""
    from backend.session import session_manager

    session_id = populate(server, A, "Rolling buffer cache")
    stored = next(s for s in session_manager.sessions.values() if s.session_id == session_id)
    step = stored.report["learning_plan"][0]["concept"]
    assert server.post(f"/api/session/{session_id}/adaptive-plan/confirm", params={"confirm": "true"}, headers=A).status_code == 200
    assert server.post(f"/api/session/{session_id}/adaptive-plan/override", json={"concept": step, "action": "reject"}, headers=A).status_code == 200
    assert server.post(f"/api/session/{session_id}/plan-start", params={"date": "2026-12-01"}, headers=A).status_code == 200
    assert server.post(f"/api/session/{session_id}/suggestions/dismiss", params={"concept": step}, headers=A).status_code == 200
    stored = next(s for s in session_manager.sessions.values() if s.session_id == session_id)
    stored.quiz_attempts.append({"question_id": "Softmax:1", "concept": "Softmax", "outcome": "missed", "graded": True, "correct": False, "confidence": "high", "format": "choice", "options": 4, "confused_with": "Attention", "at": "2026-12-02T10:00:00Z"})
    body = server.get("/api/me/export", headers=A).json()
    assert body["schema_version"] == account_data.SCHEMA_VERSION == 2
    record = next(r for r in body["session_records"] if r["session_id"] == session_id)
    assert record["quiz_attempts"][-1] == stored.quiz_attempts[-1]  # the answer itself, not a count
    assert record["adaptation_confirmed"] is True and record["adaptive_overrides"] == {step: "reject"} and record["plan_start"] == "2026-12-01"
    assert step in record["dismissed_suggestions"] and isinstance(record["known"], list) and isinstance(record["studied"], list)
    assert len(record["quiz_attempts"]) == next(s for s in body["sessions"] if s["session_id"] == session_id)["quiz_attempts"]  # the summary's count and the records agree
    assert "Window attention" not in json.dumps(body["session_records"])


def test_a_session_record_is_bounded_and_says_what_it_cut(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(account_data, "MAX_SESSION_ATTEMPTS", 3)
    session = SimpleNamespace(session_id="s", paper_title="t", created_at=1.0, profile=None, plan_start=None, report={}, dismissed_suggestions=[], quiz_attempts=[{"question_id": f"Softmax:{n}"} for n in range(5)])
    record = account_data.session_record(session)
    assert len(record["quiz_attempts"]) == 3 and record["attempts_truncated"] == 2
