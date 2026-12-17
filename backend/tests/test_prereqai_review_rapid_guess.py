"""Spaced review applies the same provisional rapid-guess rule as the diagnostic (17 Dec audit task 9): a multiple-choice or true/false review answer given under
mastery_model.RAPID_GUESS_SECONDS after its serving's `served_at` is checked and explained but not recorded, and the schedule does not move; a slower one is recorded; a typed
cloze answer is never rapid. The 3-second value is the provisional threshold accepted on 16 Dec, not a validated one."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from backend import learner_profile, review_servings, spaced_review
from backend.main import app
from backend.tutor import quiz_session

pytestmark = pytest.mark.prereqai
client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)


@pytest.fixture
def path(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path))
    target = learner_profile.profile_path(str(tmp_path), "rv")
    earlier = spaced_review.now() - timedelta(days=4)
    learner_profile.record_quiz(target, "Attention:1", "Attention", "knew", moment=earlier, graded={"correct": True, "confidence": "high", "answer_format": "choice"})
    learner_profile.record_quiz(target, "paper~p-abc123:1", "Attention", "missed", moment=earlier, paper_item={"kind": "cloze", "prompt": "Each head computes _____ over the keys of every token in the sequence before the projection.",
                                "answer": "attention", "quotation": "Each head computes attention over the keys of every token in the sequence before the projection.", "section": "2", "paper": "P", "aliases": [], "page_number": 2})
    learner_profile.record_quiz(target, "claim~p-def456:1", "Attention", "missed", moment=earlier, paper_item={"kind": "claim", "prompt": "True or false (answer true or false): Attention weighs every token.",
                                "answer": "true", "quotation": "Attention weighs every token.", "section": "2", "paper": "P", "aliases": [], "page_number": 2})
    return target


def _answer(question_id, wait, monkeypatch, **reply):
    served = client.get("/api/review/question", params={"question_id": question_id, "profile": "rv"}).json()
    later = spaced_review.now() + timedelta(seconds=wait)
    monkeypatch.setattr(spaced_review, "now", lambda: later)
    if "choice" in reply and reply["choice"] is None:
        _, _, item = quiz_session._lookup(question_id)
        reply["choice"] = served["options"].index(item["answer"])
    body = client.post("/api/review/answer", json={"question_id": question_id, "confidence": "high", "profile": "rv", "serving": served["serving"], **reply}).json()
    monkeypatch.undo()
    return body


def _entry(path, question_id):
    return learner_profile.load_full(path)[0]["quiz"][question_id]


@pytest.mark.parametrize("question_id,reply", [("Attention:1", {"choice": None}), ("claim~p-def456:1", {"choice": 0})])
def test_a_rapid_choice_review_answer_is_checked_but_not_recorded(path, monkeypatch, rapid_guessing, question_id, reply):
    before = _entry(path, question_id)
    body = _answer(question_id, 0.5, monkeypatch, **reply)
    assert body["status"] == "success" and body["correct"] is True and body["evidence"] == "rapid" and body["recorded"] is False
    assert "rapid-guess threshold" in body["note"] and "provisional" in body["note"] and body["next_review"] == before["due"]
    assert _entry(path, question_id) == before  # neither evidence nor schedule moved


@pytest.mark.parametrize("question_id,reply", [("Attention:1", {"choice": None}), ("claim~p-def456:1", {"choice": 0})])
def test_a_considered_review_answer_is_recorded(path, monkeypatch, rapid_guessing, question_id, reply):
    before = _entry(path, question_id)
    body = _answer(question_id, 12.0, monkeypatch, **reply)
    assert body["evidence"] == "assessed" and body["recorded"] is True
    assert _entry(path, question_id).get("graded_attempts", 0) == before.get("graded_attempts", 0) + 1


def test_a_typed_cloze_review_answer_is_never_rapid(path, monkeypatch, rapid_guessing):
    body = _answer("paper~p-abc123:1", 0.2, monkeypatch, attempt="attention")
    assert body["evidence"] == "assessed" and body["recorded"] is True and body["correct"] is True


def test_the_threshold_is_the_diagnostic_one_and_a_serving_without_a_time_is_never_rapid(rapid_guessing):
    from backend import mastery_model

    assert rapid_guessing == mastery_model.RAPID_GUESS_SECONDS == 3.0
    moment = spaced_review.now()
    assert review_servings.response_seconds({"served_at": spaced_review.stamp(moment - timedelta(seconds=2))}, moment) == pytest.approx(2.0, abs=1.0)
    assert review_servings.response_seconds({}, moment) is None and not mastery_model.rapid_guess(None)
