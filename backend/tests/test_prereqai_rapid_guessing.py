"""An answer given faster than a person can read the question (mastery_model.RAPID_GUESS_SECONDS, a PROVISIONAL threshold not fitted to learners) is a rapid guess: it is left out
of the mastery evidence and of the learner profile, and the reason says so. Slower answers and answers without a time are unchanged."""

import time

import pytest
from fastapi.testclient import TestClient

from backend import learner_profile, mastery_model
from backend.main import app
from backend.session import session_manager
from backend.tutor import quiz_session

pytestmark = pytest.mark.prereqai
client = TestClient(app, base_url="http://localhost")


def _attempt(n, seconds=None, evidence=None):
    return {"question_id": f"Softmax::q{n}", "concept": "Softmax", "outcome": "knew", "correct": True, "confidence": "high", "graded": evidence is None, "revealed": False,
            **({"seconds": seconds} if seconds is not None else {}), **({"evidence": evidence} if evidence else {}), "at": f"2026-12-{1 + 2 * n:02d}T10:00:00Z"}


def test_the_threshold_is_declared_and_only_known_short_times_are_rapid(rapid_guessing):
    assert rapid_guessing == 3.0
    assert mastery_model.rapid_guess(0.0) and mastery_model.rapid_guess(2.9)
    assert not mastery_model.rapid_guess(3.0) and not mastery_model.rapid_guess(40) and not mastery_model.rapid_guess(None) and not mastery_model.rapid_guess(True)


def test_rapid_answers_add_no_evidence_and_are_named_in_the_reason(rapid_guessing):
    slow = [_attempt(n, seconds=30) for n in range(3)]
    with_rapid = slow + [_attempt(n, seconds=0.4, evidence="rapid") for n in range(3, 9)]
    plain, mixed = mastery_model.estimate_attempts(slow), mastery_model.estimate_attempts(with_rapid)
    assert mixed["p"] == plain["p"] and mixed["answers"] == plain["answers"] == 3
    assert mixed["rapid_answers"] == 6 and "6 answers given in under 3 seconds were left out" in mixed["reason"] and "provisional" in mixed["reason"]
    assert "rapid_answers" not in plain


def test_answers_without_a_time_are_unchanged():
    legacy = [_attempt(n) for n in range(8)]
    timed = [_attempt(n, seconds=20) for n in range(8)]
    assert mastery_model.estimate_attempts(legacy) == mastery_model.estimate_attempts(timed)


def _answer(sid, served, wait=0.0):
    concept, _, item = quiz_session._lookup(served["question_id"])
    pending = session_manager.get(sid).quiz_pending[served["question_id"]]
    pending["served_at"] -= wait  # as if the learner took `wait` seconds to answer
    return client.post(f"/api/session/{sid}/diagnostic/answer", json={"question_id": served["question_id"], "choice": pending["options"].index(item["answer"]), "confidence": "high"}).json()


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "s"))
    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path / "p"))
    with open("examples/prerequisites/sample-paper.pdf", "rb") as handle:
        return client.post("/api/prerequisites/analyze", files={"paper": ("s.pdf", handle, "application/pdf")}, data={"profile": "rapid"}).json()["session_id"]


def _profile_entries():
    full = learner_profile.load_full(learner_profile.profile_path(learner_profile.configured_directory(), "rapid"))[0]
    return [entry for entry in (full.get("quiz") or {}).values() if entry.get("graded_attempts")]


def test_through_the_api_a_rapid_right_answer_is_neither_evidence_nor_saved(session, rapid_guessing):
    served = client.get(f"/api/session/{session}/diagnostic/question", params={"concept": "Softmax"}).json()
    body = _answer(session, served)
    row = next(r for r in body["progress"]["concepts"] if r["concept"] == "Softmax")
    assert row["graded_attempts"] == 0 and row["rapid_guesses"] == 1 and row["self_reported"] == 0 and row["status"] == "not_assessed" and "rapid guess" in row["reason"]
    assert "self-reported" not in row["reason"]  # nothing was self-reported: the label says what happened (17 Dec task 9)
    assert body["review"]["recorded"] is False and body["review"]["evidence"] == "rapid" and body["verdict"]["evidence"] == "rapid"
    assert _profile_entries() == []


def test_through_the_api_a_considered_answer_still_counts(session, rapid_guessing):
    served = client.get(f"/api/session/{session}/diagnostic/question", params={"concept": "Softmax"}).json()
    body = _answer(session, served, wait=12.0)
    row = next(r for r in body["progress"]["concepts"] if r["concept"] == "Softmax")
    assert row["graded_attempts"] == 1 and row["rapid_guesses"] == 0
    assert len(_profile_entries()) == 1


def test_a_human_paced_wait_is_measured_from_serving(session, rapid_guessing):
    served = client.get(f"/api/session/{session}/diagnostic/question", params={"concept": "Softmax"}).json()
    assert session_manager.get(session).quiz_pending[served["question_id"]]["served_at"] <= time.time()
