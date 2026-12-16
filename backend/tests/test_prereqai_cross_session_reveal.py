"""An answer revealed in one session is not graded as evidence in another session of the same learner profile, or in review, within REVEAL_HOURS (16 Dec audit task 2)."""
import json
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from backend import learner_profile, review_servings, spaced_review
from backend.main import app
from backend.session import session_manager
from backend.tutor import quiz_session

pytestmark = pytest.mark.prereqai
MIXTRAL = "backend/prereqai_eval/benchmark/pdfs/mixtral.pdf"
client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path / "profiles"))
    return tmp_path


def _new(profile="xr"):
    with open(MIXTRAL, "rb") as handle:
        return client.post("/api/prerequisites/analyze", files={"paper": ("m.pdf", handle, "application/pdf")}, data={"profile": profile} if profile else {}).json()["session_id"]


def _entry(question_id):
    return learner_profile.load_full(learner_profile.profile_path(learner_profile.configured_directory(), "xr"))[0]["quiz"].get(question_id) or {}


def _paper_reveal_then_answer(clock=None):
    a, b = _new(), _new()
    question = client.get(f"/api/session/{a}/paper-quiz", params={"kinds": "comprehension"}).json()["questions"][0]["question_id"]
    answer = client.post(f"/api/session/{a}/paper-quiz/reveal", json={"question_id": question}).json()["answer"]
    if clock:
        clock()
    return question, client.post(f"/api/session/{b}/paper-quiz/answer", json={"question_id": question, "attempt": answer, "confidence": "high"}).json()


def test_a_paper_answer_revealed_in_session_a_is_not_recorded_in_session_b(env):
    question, body = _paper_reveal_then_answer()
    assert body["verdict"]["correct"] is True and body["review"]["recorded"] is False and body["review"]["saved"] is False
    assert _entry(question).get("graded_attempts", 0) == 0
    assert learner_profile.load_reveals(learner_profile.profile_path(learner_profile.configured_directory(), "xr"))[question]


def test_grading_resumes_after_the_reveal_window(env, monkeypatch):
    later = spaced_review.now() + timedelta(hours=review_servings.REVEAL_HOURS + 1)
    question, body = _paper_reveal_then_answer(lambda: monkeypatch.setattr(spaced_review, "now", lambda: later))
    assert body["review"]["saved"] is True and _entry(question)["graded_attempts"] == 1


def test_a_diagnostic_answer_revealed_in_another_session_is_not_recorded_and_review_says_not_graded(env):
    a, b = _new(), _new()
    question = client.get(f"/api/session/{a}/diagnostic/question").json()["question_id"]
    assert client.post(f"/api/session/{a}/quiz/reveal", json={"question_id": question}).status_code == 200
    concept, _, item = quiz_session._lookup(question)
    client.get(f"/api/session/{b}/diagnostic/question", params={"concept": concept})
    pending = session_manager.get(b).quiz_pending.get(question)
    assert pending, "session B serves the same first question of the concept"
    body = client.post(f"/api/session/{b}/diagnostic/answer", json={"question_id": question, "choice": pending["options"].index(item["answer"]), "confidence": "high"}).json()
    assert body["review"]["recorded"] is False and _entry(question).get("graded_attempts", 0) == 0
    learner_profile.record_quiz(learner_profile.profile_path(learner_profile.configured_directory(), "xr"), question, concept, "missed")  # now in the profile, so review can serve it
    served = client.get("/api/review/question", params={"question_id": question, "profile": "xr"}).json()
    assert served["graded"] is False


def test_a_session_without_a_profile_is_unaffected(env, monkeypatch):
    monkeypatch.delenv("PREREQAI_PROFILE_DIR")
    a = _new(None)
    question = client.get(f"/api/session/{a}/paper-quiz", params={"kinds": "comprehension"}).json()["questions"][0]["question_id"]
    assert "warning" not in client.post(f"/api/session/{a}/paper-quiz/reveal", json={"question_id": question}).json()
    assert not list((env / "profiles").glob("*.json"))


def test_reveals_are_kept_beside_the_quiz_history_and_an_old_profile_still_loads(env):
    path = learner_profile.profile_path(learner_profile.configured_directory(), "old")
    learner_profile.record_quiz(path, "Softmax:1", "Softmax", "knew")
    before = learner_profile.load_full(path)
    learner_profile.record_reveal(path, "Softmax:2")
    assert learner_profile.load_full(path) == before and set(learner_profile.load_reveals(path)) == {"Softmax:2"}
    learner_profile.record_quiz(path, "Softmax:1", "Softmax", "knew")  # a later write keeps the reveal
    assert "Softmax:2" in learner_profile.load_reveals(path)
    data = json.loads(path.read_text())
    data["reveals"] = {"Softmax:3": "not a time", "bad": "2026-01-01T00:00:00Z"}
    path.write_text(json.dumps(data))
    assert learner_profile.load_reveals(path) == {} and learner_profile.load_full(path)[1] == ""
