from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from backend import learner_profile, spaced_review
from backend.api import review_routes
from backend.main import app
from backend.session import session_manager
from backend.tutor.quiz_session import ASKABLE

pytestmark = pytest.mark.prereqai
client = TestClient(app, raise_server_exceptions=False)
CONCEPT = "Softmax"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path / "profiles"))
    session_manager.sessions.clear()
    yield tmp_path
    session_manager.sessions.clear()


def _path(env):
    return env / "profiles" / "me.json"


def _seed(env, days_ago, answers=6):
    """Six right, confident, assessed answers to the concept's three questions, a day apart, ending `days_ago` days ago."""
    for n in range(answers):
        moment = spaced_review.now() - timedelta(days=days_ago + answers - n)
        learner_profile.record_quiz(_path(env), f"{CONCEPT}:{n % 3 + 1}", CONCEPT, "knew", moment=moment, graded={"correct": True, "confidence": "high"})


def _status(env):
    return next(i for i in learner_profile.mastery(learner_profile.load_full(_path(env))[0]["quiz"]) if i["concept"] == CONCEPT)


def _choice(question, wanted_right=True):
    item = ASKABLE[CONCEPT][int(question["question_id"].rpartition(":")[2]) - 1]
    index = question["options"].index(item["answer"])
    return index if wanted_right else (index + 1) % len(question["options"])


def _serve(profile="me", question_id=f"{CONCEPT}:1"):
    return client.get("/api/review/question", params={"question_id": question_id, "profile": profile}).json()


def _answer(question, right, confidence="medium"):
    return client.post("/api/review/answer", json={"question_id": question["question_id"], "choice": _choice(question, right), "confidence": confidence, "profile": "me"}).json()


def test_a_review_question_comes_with_options_and_never_the_answer(env):
    _seed(env, 1)
    question = _serve()
    assert question["status"] == "success" and len(question["options"]) == 4 and question["confidence_levels"] == ["low", "medium", "high"]
    assert ASKABLE[CONCEPT][0]["answer"] in question["options"] and "answer" not in question


def test_the_server_grades_the_choice_and_derives_the_review_grade_from_correctness_and_confidence(env):
    _seed(env, 1)
    assert [review_routes.derive_grade(*pair) for pair in ((False, "high"), (True, "low"), (True, "medium"), (True, "high"))] == ["again", "hard", "good", "easy"]
    right = _answer(_serve(), True, "high")
    assert right["correct"] is True and right["grade"] == "easy" and right["evidence"] == "assessed" and right["next_review"] and right["answer"]
    wrong = _answer(_serve(), False, "high")
    assert wrong["correct"] is False and wrong["grade"] == "again" and "sure" in wrong["calibration"]


def test_a_graded_review_is_recorded_as_assessed_evidence_with_its_history(env):
    _seed(env, 1)
    before = learner_profile.load_full(_path(env))[0]["quiz"][f"{CONCEPT}:1"]
    _answer(_serve(), False, "high")
    entry = learner_profile.load_full(_path(env))[0]["quiz"][f"{CONCEPT}:1"]
    assert entry["graded_attempts"] == before["graded_attempts"] + 1 and entry["high_confidence_wrong"] == before.get("high_confidence_wrong", 0) + 1
    assert entry["graded_history"][-1].startswith("0h@") and entry["last_grade"] == "again" and entry["streak"] == 0


def test_bad_requests_are_refused_without_touching_the_profile(env):
    _seed(env, 1)
    snapshot = _path(env).read_text(encoding="utf-8")
    question = _serve()
    base = {"question_id": question["question_id"], "profile": "me"}
    assert client.post("/api/review/answer", json={**base, "choice": 9, "confidence": "high"}).status_code == 422
    assert client.post("/api/review/answer", json={**base, "choice": 0, "confidence": "certain"}).status_code == 422
    assert client.post("/api/review/answer", json={**base, "question_id": "Softmax:3x", "choice": 0, "confidence": "high"}).status_code == 404
    assert client.get("/api/review/question", params={"question_id": f"{CONCEPT}:3", "profile": "me"}).status_code in (200, 404)
    assert client.post("/api/review/answer", json={**base, "choice": 0, "confidence": "high", "profile": "../x"}).status_code == 404
    assert _path(env).read_text(encoding="utf-8") == snapshot


def test_self_graded_reviews_move_the_schedule_but_never_the_mastery_estimate(env):
    _seed(env, 1)
    before = _status(env)
    for grade in ("easy", "good", "again", "easy"):
        reply = client.post("/api/review/grade", json={"question_id": f"{CONCEPT}:1", "concept": CONCEPT, "grade": grade, "profile": "me"}).json()
        assert reply["status"] == "success" and reply["evidence"] == "self_reported"
    after = _status(env)
    for field in ("p_mastery", "mastery_low", "mastery_high", "graded_attempts", "graded_correct"):
        assert after[field] == before[field], field


def test_a_lapsed_concept_recovers_through_repeated_graded_reviews(env, monkeypatch):
    _seed(env, 200, answers=9)  # two of the three questions are Easy ones, which count for less
    lapsed = _status(env)
    assert lapsed["status"] == "needs_refresh", lapsed
    start = spaced_review.now()
    status = []
    for day in range(6):  # one graded review a day, answered correctly with confidence
        monkeypatch.setattr(spaced_review, "now", lambda day=day: start + timedelta(days=day))
        question = _serve(question_id=f"{CONCEPT}:{day % 3 + 1}")
        assert _answer(question, True, "high")["correct"] is True
        status.append(learner_profile.mastery(learner_profile.load_full(_path(env))[0]["quiz"], start + timedelta(days=day, hours=1))[0]["status"])
    assert status[-1] == "mastered", status
