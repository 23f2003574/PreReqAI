"""What the learner got wrong in earlier sessions reaches the plan of a new paper: assessed failures in the profile add time and list the missed questions, and challenge a subject called known. Self-reported, thin, mixed or since-recovered evidence does not."""
from datetime import timedelta
from types import SimpleNamespace

import pytest

from backend import adaptive_plan, learner_profile, spaced_review
from backend.prerequisites.prerequisite_paths import KNOWN_REASON

pytestmark = pytest.mark.prereqai
NOW = spaced_review.now()


def report(known=()):
    steps = [name for name in ("Calculus", "Probability", "Neural Networks") if name not in known]
    return {"learning_plan": [{"concept": name, "estimated_hours": 4.0} for name in steps], "math_plan": [],
            "missing_prerequisites": [{"concept": n, "importance": "essential"} for n in steps] + [{"concept": n, "importance": None, "reason": KNOWN_REASON} for n in known], "study_progress": []}


def answered(concept, *results, confidence="medium", graded=True, quiz=None):
    """A profile's quiz history after these right/wrong answers, one a day, going round the concept's three questions."""
    quiz = dict(quiz or {})
    for number, correct in enumerate(results):
        question, at = f"{concept}:{number % 3 + 1}", NOW - timedelta(days=len(results) - number)
        quiz[question] = spaced_review.update(quiz.get(question), concept, "knew" if correct else "missed", at, {"correct": correct, "confidence": confidence, "seconds": 20} if graded else None)
    return quiz


def change(result, concept):
    return next((a for a in result["adjustments"] if a["concept"] == concept), None)


def propose(quiz, known=(), attempts=(), overrides=None):
    return adaptive_plan.propose(report(known), list(attempts), overrides, None, quiz)


def attempt(concept, correct, number=1):
    return {"graded": True, "concept": concept, "correct": correct, "confidence": "medium", "question_id": f"{concept}:{number}", "at": spaced_review.stamp(NOW)}


def test_a_new_plan_gives_more_time_to_a_concept_failed_in_earlier_sessions():
    result = propose(answered("Calculus", False, False, False))
    step = change(result, "Calculus")
    assert step["action"] == "remediate" and step["adjusted_hours"] == 6.0 and step["evidence"]["source"] == "profile" and "earlier sessions" in step["reason"] and step["can_override"]
    assert {item["question_id"] for item in result["remediation"]["Calculus"]} == {"Calculus:1", "Calculus:2", "Calculus:3"}
    assert result["hours_after"] == result["hours_before"] + 2.0 and change(result, "Probability") is None


def test_repeated_confident_misses_count():
    assert change(propose(answered("Probability", False, False, confidence="high")), "Probability")["action"] == "remediate"


@pytest.mark.parametrize("quiz", [
    answered("Calculus", False, False, False, graded=False),  # what the learner says about themselves is not an assessment
    answered("Calculus", False),  # one miss
    answered("Calculus", True, False, True, True),  # mostly right
    answered("Calculus", False, False, True, True, True, True, True, confidence="high"),  # recovered since
    {}, None])
def test_other_evidence_leaves_the_plan_alone(quiz):
    result = propose(quiz)
    assert (change(result, "Calculus") or {"action": "keep"})["action"] != "remediate" and result["hours_after"] <= result["hours_before"]


def test_a_subject_called_known_is_planned_again_when_the_profile_shows_failures():
    step = change(propose(answered("Calculus", False, False, False), known=("Calculus",)), "Calculus")
    assert step["action"] == "reinstate" and step["adjusted_hours"] > 0 and "you said you know this" in step["reason"] and "earlier sessions" in step["reason"]
    assert change(propose(answered("Calculus", True, True), known=("Calculus",)), "Calculus") is None  # nothing against the claim


def test_the_learner_can_keep_the_original_hours():
    result = propose(answered("Calculus", False, False, False), overrides={"Calculus": "reject"})
    assert change(result, "Calculus")["overridden"] and result["hours_after"] == result["hours_before"] and "Calculus" not in result["remediation"]


def test_this_sessions_answers_decide_once_there_are_enough_of_them():
    failed = answered("Calculus", False, False, False)
    one = change(propose(failed, attempts=[attempt("Calculus", True)]), "Calculus")
    enough = change(propose(failed, attempts=[attempt("Calculus", True, n) for n in (1, 2, 3)]), "Calculus")
    assert one["action"] == "remediate" and enough["action"] != "remediate" and "source" not in enough["evidence"]


def test_the_schedule_of_a_new_paper_follows_the_saved_profile(tmp_path, monkeypatch):
    monkeypatch.setenv(learner_profile.PROFILE_DIR_ENV, str(tmp_path))
    learner_profile.save(tmp_path / "me.json", [], [], answered("Calculus", False, False, False))
    adapted = adaptive_plan.session_report(SimpleNamespace(profile="me", report=report(), quiz_attempts=[]))
    assert {s["concept"]: s["estimated_hours"] for s in adapted["learning_plan"]} == {"Calculus": 6.0, "Probability": 4.0, "Neural Networks": 4.0}
