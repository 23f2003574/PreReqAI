"""A curriculum holds the mathematics its papers need: the same steps and hours as each paper's own calendar, a step two papers share once, and nothing the learner has shown or done."""
from datetime import date
from types import SimpleNamespace

import pytest

from backend import curriculum, study_calendar
from backend.platform.prereqai_platform import PreReqAIPlatform
from backend.session import session_manager

pytestmark = pytest.mark.prereqai
PDFS = "backend/prereqai_eval/benchmark/pdfs/"
TODAY = date(2026, 12, 22)


def session(identifier, subjects, mathematics, done=(), **extra):
    report = {"paper": {"title": f"Paper {identifier}"}, "learning_plan": [{"concept": n, "estimated_hours": h} for n, h in subjects.items()],
              "math_plan": [{"concept": n, "estimated_hours": h, **({"skipped": True} if n in extra.get("skipped", ()) else {})} for n, h in mathematics.items()],
              "missing_prerequisites": [{"concept": n, "importance": "essential"} for n in subjects], "study_progress": [{"concept": n, "completed": True} for n in done]}
    return SimpleNamespace(session_id=identifier, paper_title=f"Paper {identifier}", paper=SimpleNamespace(references=[]), report=report, quiz_attempts=[], profile=None)


def steps(result):
    return {step["concept"]: step["hours"] for step in result["steps"]}


def test_mathematics_steps_are_planned_after_the_subjects_and_shared_ones_once():
    a = session("a", {"Probability": 10.0}, {"Math: Entropy": 2.0, "Math: Logarithms": 1.0})
    b = session("b", {"Probability": 10.0, "Statistics": 9.0}, {"Math: Entropy": 2.0, "Math: Gradients": 3.0})
    result = curriculum.build_curriculum([a, b], today=TODAY)
    assert steps(result) == {"Probability": 10.0, "Math: Entropy": 2.0, "Math: Logarithms": 1.0, "Statistics": 9.0, "Math: Gradients": 3.0}
    assert result["hours"]["separate"] == 37.0 and result["hours"]["combined"] == 25.0 and result["hours"]["saved_by_sharing"] == 12.0
    shared = {row["concept"]: row["papers"] for row in result["shared_prerequisites"]}
    assert shared["Math: Entropy"] == ["Paper a", "Paper b"] and "Math: Gradients" not in shared
    assert [s["concept"] for s in result["steps"]][:1] == ["Probability"] and result["calendar"]["remaining_hours"] == 25.0


def test_studied_and_skipped_mathematics_is_left_out():
    result = curriculum.build_curriculum([session("a", {"Probability": 10.0}, {"Math: Entropy": 2.0, "Math: Logarithms": 1.0, "Math: Gradients": 3.0}, done=["Math: Entropy"], skipped=["Math: Gradients"])])
    assert set(steps(result)) == {"Probability", "Math: Logarithms"}


def test_a_report_saved_before_there_was_a_mathematics_plan_still_works():
    old = session("a", {"Probability": 10.0}, {})
    del old.report["math_plan"]
    assert steps(curriculum.build_curriculum([old])) == {"Probability": 10.0}


def test_real_papers_curriculum_is_the_work_of_their_calendars():
    platform, sessions = PreReqAIPlatform(), []
    try:
        for name in ("mixtral", "dpo"):
            sessions.append(session_manager.get(platform.analyze(f"{PDFS}{name}.pdf")["session_id"]))
        own = [{s.concept: s.estimated_hours for s in study_calendar.plan_inputs(one.report)[0]} for one in sessions]
        assert any(name.startswith("Math: ") for plan in own for name in plan)
        for one, plan in zip(sessions, own):
            assert steps(curriculum.build_curriculum([one])) == plan
        both = curriculum.build_curriculum(sessions)
        assert set(steps(both)) == set(own[0]) | set(own[1]) and both["hours"]["separate"] == round(sum(sum(plan.values()) for plan in own), 2)
    finally:
        for one in sessions:
            session_manager.delete(one.session_id)
