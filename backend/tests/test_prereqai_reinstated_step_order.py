"""Subjects planned again are laid out foundations first: after what they build on and before what builds on them, in the proposal, in the adapted plan and on the calendar."""
from datetime import date

import pytest

from backend import adaptive_plan, study_calendar
from backend.prerequisites.prerequisite_learning_planner import PrerequisiteLearningPlanner
from backend.prerequisites.prerequisite_paths import KNOWN_REASON

pytestmark = pytest.mark.prereqai
GRAPH = PrerequisiteLearningPlanner._needs()


def report(steps, known, importance=None):
    return {"learning_plan": [{"concept": name, "estimated_hours": 4.0} for name in steps], "math_plan": [{"concept": "Math: Entropy", "estimated_hours": 2.0}],
            "missing_prerequisites": [{"concept": n, "importance": importance} for n in steps] + [{"concept": n, "importance": None, "reason": KNOWN_REASON} for n in known], "study_progress": []}


def misses(*concepts):
    return [{"graded": True, "concept": c, "correct": False, "confidence": "high", "question_id": f"{c}:{i}"} for c in concepts for i in (1, 2, 3)]


def orders(paper, attempts, overrides=None):
    """The concept order in the proposal, in the adapted plan and on the calendar."""
    proposal = [item["concept"] for item in adaptive_plan.propose(paper, attempts, overrides)["plan"]]
    adapted = adaptive_plan.adapted_report(paper, attempts, overrides)
    steps, importance, _ = study_calendar.plan_inputs(adapted)
    days = study_calendar.build_calendar(steps, importance, 3.0, date(2026, 12, 22))["days"]
    return proposal, [step.concept for step in steps], list(dict.fromkeys(item["concept"] for day in days for item in day["items"]))


def assert_foundations_first(names):
    for concept in names:
        early = [need for need in PrerequisiteLearningPlanner._closure(concept, GRAPH) if need in names and names.index(need) > names.index(concept)]
        assert not early, f"{concept} before {early} in {names}"


CASES = [
    (["Neural Networks", "Attention"], ["Linear Algebra", "Calculus", "Optimization", "Probability"], ["Neural Networks"]),  # several root causes at once
    (["Neural Networks", "Attention"], ["Optimization", "Calculus", "Linear Algebra"], ["Neural Networks", "Attention"]),
    (["Probability", "Attention"], ["Linear Algebra"], ["Linear Algebra"]),  # called known and failed directly, needed by a planned step
    (["Statistics"], ["Neural Networks", "Linear Algebra", "Calculus"], ["Neural Networks"]),  # the failed subject and its own foundations, all called known
    (["Statistics"], ["Probability", "Neural Networks", "Calculus"], ["Neural Networks", "Calculus", "Statistics"]),
]


@pytest.mark.parametrize("importance", [None, "essential"])
@pytest.mark.parametrize("steps, known, failed", CASES)
def test_reinstated_steps_follow_the_prerequisite_graph_everywhere(steps, known, failed, importance):
    found = orders(report(steps, known, importance), misses(*failed))
    for names in found:
        assert_foundations_first(names)
        assert set(steps) | {"Math: Entropy"} < set(names)
    assert found[0] == found[1]  # the plan is scheduled from the order the learner is shown
    assert [n for n in found[0] if n in steps] == steps  # the plan's own steps keep their order


@pytest.mark.parametrize("known", [["Calculus", "Linear Algebra", "Optimization"], ["Optimization", "Linear Algebra", "Calculus"]])
def test_the_order_the_learner_listed_subjects_in_does_not_matter(known):
    names = orders(report(["Neural Networks"], known), misses("Neural Networks"))[0]
    assert names[-2:] == ["Neural Networks", "Math: Entropy"] and names.index("Calculus") < names.index("Neural Networks") and names.index("Linear Algebra") < names.index("Neural Networks")


def test_a_reinstated_subject_nothing_needs_goes_after_the_plans_subjects_and_before_the_mathematics():
    assert orders(report(["Statistics"], ["Graphs"]), misses("Graphs"))[0] == ["Statistics", "Graphs", "Math: Entropy"]


def test_the_listed_changes_follow_the_same_order():
    result = adaptive_plan.propose(report(["Statistics"], ["Neural Networks", "Linear Algebra", "Calculus"]), misses("Neural Networks"))
    listed = [a["concept"] for a in result["adjustments"] if a["action"] == "reinstate"]
    assert listed == [p["concept"] for p in result["plan"] if p.get("reinstated")] and listed[-1] == "Neural Networks"


def test_a_rejected_step_stays_listed_without_time_and_off_the_calendar():
    paper = report(["Neural Networks"], ["Calculus"])
    proposal, adapted, days = orders(paper, misses("Neural Networks"), {"Calculus": "reject"})
    assert proposal.index("Calculus") < proposal.index("Neural Networks") and "Calculus" not in adapted and "Calculus" not in days
