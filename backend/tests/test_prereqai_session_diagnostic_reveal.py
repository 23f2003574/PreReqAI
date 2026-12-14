"""A session-diagnostic answer given right after the same question's answer was shown is practice: it is checked and explained, but it is not graded evidence in the session and is not
recorded in the learner profile, so mastery and the review interval do not move. Before 14 Dec 2026 a wrong answer, the shown answer, and a right re-answer seconds later recorded two graded
attempts and moved the interval from 4 h to 24 h (the /api/review fix of 7ea9025 did not cover this route)."""
from datetime import timedelta
import time

import pytest
from fastapi.testclient import TestClient

from backend import learner_profile, spaced_review
from backend.main import app
from backend.platform import platform
from backend.session import session_manager
from backend.tutor import diagnostic, quiz_session

pytestmark = pytest.mark.prereqai
SAMPLE = "examples/prerequisites/sample-paper.pdf"


@pytest.fixture
def client(tmp_path, monkeypatch):
    for name in ("PREREQAI_API_TOKENS", "PREREQAI_API_TOKEN", "PREREQAI_REQUIRE_AUTH"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "s"))
    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path / "p"))
    (tmp_path / "p").mkdir(mode=0o700)
    session_manager.sessions.clear()
    session = session_manager.get(platform.analyze(SAMPLE)["session_id"])
    session.profile = "me"
    session_manager.save(session)
    return TestClient(app, base_url="http://localhost"), session.session_id, tmp_path / "p" / "me.json"


def _answer(client, sid, concept, right, wanted=None):
    if wanted is None:
        question = client.get(f"/api/session/{sid}/diagnostic/question", params={"concept": concept}).json()
    else:  # the learner is served the same question again (the diagnostic does so once the concept's other questions are used up); arranged directly so the test does not depend on that order
        session = session_manager.get(sid)
        session.quiz_pending[wanted] = {"options": diagnostic.options_for(wanted), "served_at": time.time()}
        session_manager.save(session)
        question = {"question_id": wanted, "options": diagnostic.options_for(wanted)}
    answer = quiz_session._lookup(question["question_id"])[2]["answer"]
    index = question["options"].index(answer)
    body = client.post(f"/api/session/{sid}/diagnostic/answer", json={"question_id": question["question_id"], "choice": index if right else (index + 1) % len(question["options"]),
                                                                        "confidence": "high"}).json()
    return question["question_id"], body


def _concept():
    return next(name for name, items in quiz_session.ASKABLE.items() if len(items) >= 2 and not name.startswith("Math"))


def test_a_right_answer_after_the_answer_was_shown_is_practice_and_is_not_recorded(client):
    http, sid, profile = client
    concept = _concept()
    first, wrong = _answer(http, sid, concept, right=False)
    assert wrong["verdict"]["recorded"] is True and wrong["verdict"]["answer"]
    before = learner_profile.load_full(profile)[0]["quiz"][first]
    second, right = _answer(http, sid, concept, right=True, wanted=first)
    assert second == first and right["verdict"]["correct"] is True and right["verdict"]["recorded"] is False and right["verdict"]["evidence"] == "practice"
    after = learner_profile.load_full(profile)[0]["quiz"][first]
    assert {k: after.get(k) for k in ("graded_attempts", "graded_correct", "graded_streak", "interval_hours", "due")} == \
        {k: before.get(k) for k in ("graded_attempts", "graded_correct", "graded_streak", "interval_hours", "due")}
    assert right["assessed"][concept]["graded"] == 1 and right["assessed"][concept]["correct"] == 0  # the session does not count it as assessed either


def test_a_later_reassessment_is_graded_again(client, monkeypatch):
    http, sid, profile = client
    concept = _concept()
    first, _ = _answer(http, sid, concept, right=False)
    later = spaced_review.now() + timedelta(hours=13)
    monkeypatch.setattr(spaced_review, "now", lambda: later)
    _, right = _answer(http, sid, concept, right=True, wanted=first)
    assert right["verdict"]["recorded"] is True and learner_profile.load_full(profile)[0]["quiz"][first]["graded_attempts"] == 2


def test_the_rule_reads_only_this_questions_recent_graded_answers():
    from types import SimpleNamespace

    moment = spaced_review.now()
    session = SimpleNamespace(quiz_attempts=[{"question_id": "A:1", "format": "choice", "at": spaced_review.stamp(moment - timedelta(hours=1))},
                                             {"question_id": "B:1", "format": "choice", "at": spaced_review.stamp(moment - timedelta(hours=20))}])
    assert diagnostic.answer_shown_recently(session, "A:1", moment) and not diagnostic.answer_shown_recently(session, "B:1", moment)
    assert not diagnostic.answer_shown_recently(session, "C:1", moment)
