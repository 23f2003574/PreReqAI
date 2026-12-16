"""A question whose answer was revealed before the learner said "knew" is recorded, but it is not independent evidence of mastery."""
from types import SimpleNamespace

import pytest

from backend.tutor import quiz_session

pytestmark = pytest.mark.prereqai


def _session(*attempts):
    return SimpleNamespace(quiz_attempts=[{"question_id": f"Softmax:{n}", "concept": "Softmax", "outcome": o, "revealed": r, "graded": not r, "correct": o == "knew", "confidence": "high"} for n, (o, r) in enumerate(attempts, 1)], paper=None)


def _status(session):
    return quiz_session.progress(session)["concepts"][0]


def test_two_revealed_knew_answers_do_not_make_mastery():
    row = _status(_session(("knew", True), ("knew", True), ("knew", True)))
    assert row["status"] == "self_reported" and row["independent_attempts"] == 0 and row["revealed_attempts"] == 3 and row["knew"] == 3


def test_independent_answers_make_mastery_only_when_the_mastery_model_says_so():
    two = _status(_session(("knew", False), ("knew", False)))
    assert two["status"] == "progressing" and two["p_mastery"] == 0.62  # the 16 Dec audit case: two quick right answers are not mastery
    assert _status(_session(*[("knew", False)] * 8))["status"] == "mastered"


def test_revealed_answers_do_not_extend_an_independent_streak():
    assert _status(_session(("knew", False), ("knew", True)))["status"] == "progressing"
    row = _status(_session(("knew", True), ("knew", False), ("knew", False)))
    assert row["status"] == "progressing" and row["graded_attempts"] == 2 and row["p_mastery"] == _status(_session(("knew", False), ("knew", False)))["p_mastery"]


def test_a_miss_after_independent_knew_needs_practice():
    assert _status(_session(("knew", False), ("missed", False)))["status"] == "needs_practice"


def test_revealed_answers_never_produce_a_known_suggestion():
    paper = SimpleNamespace(study_progress=[SimpleNamespace(concept="Softmax", completed=False)])
    session = _session(*[("knew", True)] * 4)
    session.paper = paper
    assert quiz_session.known_suggestions(session) == [] and quiz_session.distinct_knew(session, "Softmax") == 0
    session = _session(*[("knew", False)] * 8)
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
