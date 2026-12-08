"""A question whose answer was revealed before the learner said "knew" is recorded, but it is not independent evidence of mastery."""
from types import SimpleNamespace

import pytest

from backend.tutor import quiz_session

pytestmark = pytest.mark.prereqai


def _session(*attempts):
    return SimpleNamespace(quiz_attempts=[{"question_id": f"Softmax:{n}", "concept": "Softmax", "outcome": o, "revealed": r} for n, (o, r) in enumerate(attempts, 1)], paper=None)


def _status(session):
    return quiz_session.progress(session)["concepts"][0]


def test_two_revealed_knew_answers_do_not_make_mastery():
    row = _status(_session(("knew", True), ("knew", True), ("knew", True)))
    assert row["status"] == "self_reported" and row["independent_attempts"] == 0 and row["revealed_attempts"] == 3 and row["knew"] == 3


def test_independent_answers_still_make_mastery():
    assert _status(_session(("knew", False), ("knew", False)))["status"] == "mastered"


def test_revealed_answers_do_not_extend_an_independent_streak():
    assert _status(_session(("knew", False), ("knew", True)))["status"] == "progressing"
    assert _status(_session(("knew", True), ("knew", False), ("knew", False)))["status"] == "mastered"


def test_a_miss_after_independent_knew_needs_practice():
    assert _status(_session(("knew", False), ("missed", False)))["status"] == "needs_practice"


def test_revealed_answers_never_produce_a_known_suggestion():
    paper = SimpleNamespace(study_progress=[SimpleNamespace(concept="Softmax", completed=False)])
    session = _session(*[("knew", True)] * 4)
    session.paper = paper
    assert quiz_session.known_suggestions(session) == [] and quiz_session.distinct_knew(session, "Softmax") == 0
    session = _session(*[("knew", False)] * 4)
    session.paper = paper
    assert [s["concept"] for s in quiz_session.known_suggestions(session)] == ["Softmax"]


def test_through_the_api_revealed_knew_is_not_mastered(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend.main import app
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "s"))
    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path / "p"))
    monkeypatch.setenv("PREREQAI_CACHE_DIR", str(tmp_path / "c"))
    client = TestClient(app, base_url="http://localhost")
    sid = client.post("/api/prerequisites/analyze", files={"paper": ("s.pdf", open("examples/prerequisites/sample-paper.pdf", "rb"), "application/pdf")}).json()["session_id"]
    body = {}
    for _ in range(3):
        qid = client.get(f"/api/session/{sid}/quiz/question", params={"concept": "Softmax"}).json()["question_id"]
        client.post(f"/api/session/{sid}/quiz/reveal", json={"question_id": qid})
        body = client.post(f"/api/session/{sid}/quiz/outcome", json={"question_id": qid, "outcome": "knew"}).json()
    row = body["progress"]["concepts"][0]
    assert row["status"] == "self_reported" and row["revealed_attempts"] == 3
