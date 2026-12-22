"""The schedule follows the whole prerequisite graph the plan is ordered with, so an essential subject is never placed before the foundations it builds on."""
import itertools
from datetime import date
from types import SimpleNamespace

import pytest

from backend import study_calendar
from backend.prerequisites.prerequisite_learning_planner import PrerequisiteLearningPlanner
from backend.prerequisites.study_time_estimator import build_schedule, schedule_order

pytestmark = pytest.mark.prereqai
FOUNDATIONS = ["Linear Algebra", "Calculus", "Optimization", "Probability"]


def steps(*names):
    return [SimpleNamespace(concept=name, estimated_hours=4.0) for name in names]


def order(names, essential):
    return [s.concept for s in schedule_order(steps(*names), {n: "essential" if n in essential else "supporting" for n in names})]


def test_an_essential_subject_waits_for_its_supporting_foundations():
    placed = order(["Linear Algebra", "Calculus", "Optimization", "Neural Networks"], {"Neural Networks"})
    assert placed == ["Linear Algebra", "Calculus", "Optimization", "Neural Networks"]


@pytest.mark.parametrize("names", list(itertools.permutations(["Linear Algebra", "Calculus", "Neural Networks", "Probability", "Attention"]))[::7])
def test_no_subject_is_scheduled_before_something_it_needs_whatever_the_plan_order(names):
    placed = order(names, {"Neural Networks", "Attention"})
    graph = PrerequisiteLearningPlanner._needs()
    for concept in names:
        assert all(placed.index(need) < placed.index(concept) for need in PrerequisiteLearningPlanner._closure(concept, graph) if need in names), placed


def test_a_need_reached_through_a_subject_outside_the_plan_still_counts():
    graph = PrerequisiteLearningPlanner._needs()
    concept, through, base = next((c, n, b) for c in graph for n in graph[c] for b in graph.get(n, ()) if b not in graph[c] and c not in (n, b))
    assert order([concept, base], {concept}) == [base, concept], through


def test_essential_still_comes_first_between_subjects_that_do_not_depend_on_each_other():
    assert order(["Graphs", "Statistics"], {"Statistics"}) == ["Statistics", "Graphs"]


def test_the_day_schedule_and_the_calendar_use_that_order():
    plan, importance = steps(*FOUNDATIONS, "Neural Networks"), {**dict.fromkeys(FOUNDATIONS, "supporting"), "Neural Networks": "essential"}
    days = [item["concept"] for day in build_schedule(plan, 3, importance) for item in day["items"]]
    dated = [item["concept"] for day in study_calendar.build_calendar(plan, importance, 3, date(2026, 12, 22), None, None)["days"] for item in day["items"]]
    for sequence in (days, dated):
        first = sequence.index("Neural Networks")
        assert {"Linear Algebra", "Calculus", "Optimization"} <= set(sequence[:first])
