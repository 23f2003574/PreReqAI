"""A few correct answers in a new session never erase mastery the learner profile already shows; misses in the session still win (23 Dec 2026)."""
from datetime import timedelta

import pytest

from backend import adaptive_plan, learner_profile, spaced_review

pytestmark = pytest.mark.prereqai
NOW = spaced_review.now()


def report():
    return {"learning_plan": [{"concept": "Attention", "estimated_hours": 8}, {"concept": "Transformer", "estimated_hours": 10}], "math_plan": [], "study_progress": [], "missing_prerequisites": []}


def mastered_profile(tmp_path):
    path = tmp_path / "amy.json"
    learner_profile.save(path, [], [], {})
    for days in (9, 5, 2):
        for number in (1, 2, 3):
            learner_profile.record_quiz(path, f"Attention:{number}", "Attention", "knew", NOW - timedelta(days=days), {"correct": True, "confidence": "medium", "seconds": 25})
    return learner_profile.load_full(path)[0]["quiz"]


def attempt(correct, number=1, confidence="medium"):
    return {"concept": "Attention", "graded": True, "correct": correct, "question_id": f"Attention:{number}", "confidence": confidence}


def change(result):
    return next(a for a in result["adjustments"] if a["concept"] == "Attention")


def test_the_profile_alone_compresses_the_step(tmp_path):
    found = change(adaptive_plan.propose(report(), [], profile=mastered_profile(tmp_path), now=NOW))
    assert found["action"] == "compress" and found["adjusted_hours"] == 2.4 and found["evidence"]["source"] == "profile"


@pytest.mark.parametrize("answers", [[attempt(True)], [attempt(True, 1), attempt(True, 2)], [attempt(True, 1, "high")]])
def test_one_or_two_correct_answers_keep_the_profiles_mastery(tmp_path, answers):
    found = change(adaptive_plan.propose(report(), answers, profile=mastered_profile(tmp_path), now=NOW))
    assert found["action"] == "compress" and found["adjusted_hours"] == 2.4 and found["evidence"]["source"] == "profile"


def test_a_repeated_correct_answer_is_not_counted_on_top_of_the_profile(tmp_path):
    quiz = mastered_profile(tmp_path)
    found = change(adaptive_plan.propose(report(), [attempt(True)] * 2, profile=quiz, now=NOW))
    assert found["evidence"]["graded"] == learner_profile.mastery(quiz, NOW)[0]["graded_attempts"]


def test_a_miss_in_this_session_still_wins_over_the_profile(tmp_path):
    found = change(adaptive_plan.propose(report(), [attempt(False)], profile=mastered_profile(tmp_path), now=NOW))
    assert found["evidence"].get("source") is None and found["action"] != "compress"


def test_graded_misses_still_trigger_remediation(tmp_path):
    found = change(adaptive_plan.propose(report(), [attempt(False, 1, "high"), attempt(False, 2, "high")], profile=mastered_profile(tmp_path), now=NOW))
    assert found["action"] == "remediate" and found["adjusted_hours"] > 8


def test_enough_session_answers_decide_alone(tmp_path):
    answers = [attempt(True, 1), attempt(True, 2), attempt(True, 3)]
    found = change(adaptive_plan.propose(report(), answers, profile=mastered_profile(tmp_path), now=NOW))
    assert found["evidence"].get("source") is None


def test_without_a_profile_one_correct_answer_changes_nothing():
    found = adaptive_plan.propose(report(), [attempt(True)])
    assert change(found)["action"] == "keep" and found["hours_after"] == found["hours_before"]
