"""The session mastery table uses the mastery model: its status, the adaptive plan's evidence and the learner profile agree (16 Dec audit task 3: two quick right answers were shown as
"mastered" while the model said p=0.62, not mastered)."""
import pytest
from fastapi.testclient import TestClient

from backend import adaptive_plan, learner_profile, mastery_model
from backend.main import app
from backend.session import session_manager
from backend.tutor import quiz_session

pytestmark = pytest.mark.prereqai
client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)


def _graded(concept, n, correct=True, day0=1, spaced=True):
    return [{"question_id": f"{concept}:{i % 3 + 1}", "concept": concept, "outcome": "knew" if correct else "missed", "revealed": False, "graded": True, "correct": correct,
             "confidence": "high", "at": f"2026-11-{day0 + (i if spaced else 0):02d}T10:00:{i:02d}Z"} for i in range(n)]


class Session:
    def __init__(self, attempts):
        self.quiz_attempts, self.paper = attempts, None


@pytest.mark.parametrize("attempts", [_graded("Softmax", 2, spaced=False), _graded("Softmax", 8), _graded("Softmax", 8, spaced=False), _graded("Softmax", 3) + _graded("Softmax", 1, False, 9)])
def test_the_session_status_equals_the_models_verdict_and_the_plans(attempts):
    row = quiz_session.progress(Session(attempts))["concepts"][0]
    estimate = mastery_model.estimate_attempts(attempts)
    assert (row["status"] == "mastered") is estimate["mastered"] is adaptive_plan.evidence_from_attempts(attempts)["Softmax"]["mastered"]
    assert (row["p_mastery"], row["mastery_low"], row["mastery_high"]) == (estimate["p"], estimate["low"], estimate["high"]) and row["reason"] == estimate["reason"]


def test_two_quick_right_answers_are_not_mastery_and_a_spaced_history_is():
    assert quiz_session.progress(Session(_graded("Softmax", 2, spaced=False)))["concepts"][0]["status"] == "progressing"
    assert quiz_session.progress(Session(_graded("Softmax", 8)))["concepts"][0]["status"] == "mastered"


def test_revealed_and_self_reported_answers_do_not_move_the_estimate():
    base = _graded("Softmax", 3)
    extra = [{"question_id": "Softmax:1", "concept": "Softmax", "outcome": "knew", "revealed": True}, {"question_id": "Softmax:2", "concept": "Softmax", "outcome": "knew", "revealed": False},
             {**base[0], "revealed": True, "evidence": "practice", "graded": False}]
    plain, padded = (quiz_session.progress(Session(a))["concepts"][0] for a in (base, base + extra))
    assert padded["p_mastery"] == plain["p_mastery"] and padded["graded_attempts"] == 3 and padded["self_reported"] == 3 and padded["knew"] == 6


def test_through_the_api_the_session_and_the_profile_agree(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "s"))
    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path / "p"))
    with open("examples/prerequisites/sample-paper.pdf", "rb") as handle:
        sid = client.post("/api/prerequisites/analyze", files={"paper": ("s.pdf", handle, "application/pdf")}, data={"profile": "agree"}).json()["session_id"]
    for _ in range(2):
        served = client.get(f"/api/session/{sid}/diagnostic/question", params={"concept": "Softmax"}).json()
        concept, _, item = quiz_session._lookup(served["question_id"])
        options = session_manager.get(sid).quiz_pending[served["question_id"]]["options"]
        body = client.post(f"/api/session/{sid}/diagnostic/answer", json={"question_id": served["question_id"], "choice": options.index(item["answer"]), "confidence": "high"}).json()
    row = next(r for r in body["progress"]["concepts"] if r["concept"] == "Softmax")
    profile = next(r for r in learner_profile.mastery(learner_profile.load_full(learner_profile.profile_path(learner_profile.configured_directory(), "agree"))[0]["quiz"]) if r["concept"] == "Softmax")
    assert row["status"] == "progressing" and row["graded_correct"] == 2 and profile["status"] == "progressing"
    assert abs(row["p_mastery"] - profile["p_mastery"]) < 0.05  # the profile's estimate also weighs question difficulty; the verdicts agree
