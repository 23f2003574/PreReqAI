"""Paper questions that enter the review queue can be served and graded by the review API (16 Dec audit task 8): every question listed as due answers 200 on /api/review/question."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from backend import learner_profile, spaced_review
from backend.main import app
from backend.session import session_manager
from backend.tutor import paper_quiz

pytestmark = pytest.mark.prereqai
DPO = "backend/prereqai_eval/benchmark/pdfs/dpo.pdf"
client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)


@pytest.fixture
def answered(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path / "profiles"))
    with open(DPO, "rb") as handle:
        sid = client.post("/api/prerequisites/analyze", files={"paper": ("dpo.pdf", handle, "application/pdf")}, data={"profile": "rev"}).json()["session_id"]
    session = session_manager.get(sid)
    items = [q for q in paper_quiz.build_comprehension(session) if q["kind"] == "claim"][:2] + paper_quiz.build(session)[:1]
    for question in items:
        kinds = "cloze" if question.get("kind", "cloze") == "cloze" else "comprehension"
        assert client.get(f"/api/session/{sid}/paper-quiz", params={"kinds": kinds}).status_code == 200
        body = client.post(f"/api/session/{sid}/paper-quiz/answer", json={"question_id": question["question_id"], "attempt": "zzz" if kinds == "cloze" else question["answer"], "confidence": "medium"}).json()
        assert body["review"]["saved"] is True
    path = learner_profile.profile_path(learner_profile.configured_directory(), "rev")
    return path, items


def _later(monkeypatch, days=3):
    moment = spaced_review.now() + timedelta(days=days)
    monkeypatch.setattr(spaced_review, "now", lambda: moment)


def test_every_due_paper_item_is_served_and_graded_with_its_quotation(answered, monkeypatch):
    path, items = answered
    entry = learner_profile.load_full(path)[0]["quiz"][items[0]["question_id"]]
    assert entry["paper_item"]["quotation"] and entry["paper_item"]["paper"] and entry["paper_item"]["kind"] == "claim"
    _later(monkeypatch)
    due = client.get("/api/review", params={"profile": "rev"}).json()["due"]
    assert {d["question_id"] for d in due} >= {q["question_id"] for q in items}
    for item in due:
        assert client.get("/api/review/question", params={"question_id": item["question_id"], "profile": "rev"}).status_code == 200, item
    for question in items:
        served = client.get("/api/review/question", params={"question_id": question["question_id"], "profile": "rev"}).json()
        assert "answer" not in served and "quotation" not in served and served["question"] == question["prompt"] and served["graded"] is True
        if question["kind"] == "claim":
            reply = {"choice": served["options"].index(question["answer"])}
        else:
            assert served["options"] == [] and served["answer_format"] == "text"
            reply = {"attempt": question["answer"]}
        before = learner_profile.load_full(path)[0]["quiz"][question["question_id"]].get("graded_attempts", 0)
        body = client.post("/api/review/answer", json={"question_id": question["question_id"], "confidence": "high", "profile": "rev", "serving": served["serving"], **reply}).json()
        assert body["correct"] is True and body["recorded"] is True and body["evidence"] == "assessed" and body["quotation"] == " ".join(question["quotation"].split())
        assert body["page_number"] == question["page_number"]
        after = learner_profile.load_full(path)[0]["quiz"][question["question_id"]]
        assert after["graded_attempts"] == before + 1 and after["concept"] == question["concept"] and after["paper_item"]["answer"] == question["answer"]


def test_a_paper_review_needs_an_answer_and_one_serving(answered, monkeypatch):
    path, items = answered
    _later(monkeypatch)
    question = items[-1]
    served = client.get("/api/review/question", params={"question_id": question["question_id"], "profile": "rev"}).json()
    assert client.post("/api/review/answer", json={"question_id": question["question_id"], "confidence": "low", "profile": "rev"}).status_code == 422
    assert client.post("/api/review/answer", json={"question_id": question["question_id"], "attempt": "x", "confidence": "low", "profile": "rev", "serving": served["serving"]}).json()["correct"] is False
    assert client.post("/api/review/answer", json={"question_id": question["question_id"], "attempt": "x", "confidence": "low", "profile": "rev", "serving": served["serving"]}).status_code == 409


def test_an_old_paper_entry_without_serving_data_is_never_listed_as_due(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path))
    path = learner_profile.profile_path(learner_profile.configured_directory(), "old")
    learner_profile.record_quiz(path, "equation~1:1", "Calculus", "knew", spaced_review.now() - timedelta(days=5))
    learner_profile.record_quiz(path, "Softmax:1", "Softmax", "missed", spaced_review.now() - timedelta(days=5))
    body = client.get("/api/review", params={"profile": "old"}).json()
    assert [d["question_id"] for d in body["due"]] == ["Softmax:1"] and body["not_reviewable"][0]["question_id"] == "equation~1:1"
    assert learner_profile.load_full(path)[1] == ""  # the profile still loads


def test_an_invalid_paper_item_makes_the_entry_invalid():
    entry = {"concept": "Softmax", "attempts": 1, "knew": 1, "missed": 0, "streak": 1, "last_outcome": "knew", "first_seen": "2026-12-01T00:00:00Z", "last_seen": "2026-12-01T00:00:00Z",
             "interval_hours": 24, "due": "2026-12-02T00:00:00Z"}
    assert learner_profile._quiz_entries({"claim~p-1:1": {**entry, "paper_item": {"kind": "claim", "prompt": "p", "answer": "true", "quotation": "q", "page_number": 2}}})["claim~p-1:1"]["paper_item"]["page_number"] == 2
    with pytest.raises(learner_profile.ProfileError):
        learner_profile._quiz_entries({"claim~p-1:1": {**entry, "paper_item": {"kind": "order", "prompt": "p", "answer": "A B C", "quotation": "q"}}})
