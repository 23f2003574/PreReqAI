"""The adaptive plan's deadline check counts every hour of the adapted plan, the reinstated steps included, and agrees with the calendar built from it."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from backend import adaptive_plan, study_calendar
from backend.main import app
from backend.prerequisites.prerequisite_paths import KNOWN_REASON
from backend.session import session_manager
from backend.tutor.quiz_session import _lookup

pytestmark = pytest.mark.prereqai
TODAY = date(2026, 12, 22)
client = TestClient(app, base_url="http://localhost")


def report():
    return {"learning_plan": [{"concept": "Probability", "estimated_hours": 10.0}, {"concept": "Attention", "estimated_hours": 8.0}], "math_plan": [{"concept": "Math: Entropy", "estimated_hours": 2.0}],
            "missing_prerequisites": [{"concept": "Probability", "importance": "supporting"}, {"concept": "Attention", "importance": "essential"}, {"concept": "Linear Algebra", "importance": None, "reason": KNOWN_REASON}], "study_progress": []}


def misses(concept, n=3):
    return [{"graded": True, "concept": concept, "correct": False, "confidence": "high", "question_id": f"{concept}:{i}"} for i in range(1, n + 1)]


def feasibility(attempts, deadline, overrides=None, **extra):
    return adaptive_plan.propose(report(), attempts, overrides, {"today": TODAY, "deadline": deadline, "daily_hours": 3.0, **extra})


def calendar(attempts, deadline, overrides=None, reserved=None):
    adapted = adaptive_plan.adapted_report(report(), attempts, overrides)
    steps, importance, studied = study_calendar.plan_inputs(adapted)
    return study_calendar.build_calendar(steps, importance, 3.0, TODAY, None, deadline, TODAY, studied, study_calendar.planned_steps(adapted), reserved)


def test_reinstated_hours_can_turn_an_achievable_deadline_infeasible():
    deadline = TODAY + timedelta(days=7)  # eight study days of three hours: enough for the 20 h planned, not with Linear Algebra again
    found = feasibility(misses("Linear Algebra"), deadline)
    assert found["feasibility"]["before"]["status"] == "achievable" and found["feasibility"]["after"]["status"] == "infeasible"
    assert found["hours_after"] > found["hours_before"] and found["feasibility"]["after"]["required_daily_hours"] == round(found["hours_after"] / 8, 2)


@pytest.mark.parametrize("attempts", [[], misses("Linear Algebra"), misses("Attention"), misses("Probability") + misses("Linear Algebra")])
@pytest.mark.parametrize("days", [2, 7, 9, 14, 30])
@pytest.mark.parametrize("overrides", [None, {"Linear Algebra": "reject"}])
def test_the_verdict_and_finish_date_are_the_calendars(attempts, days, overrides):
    deadline = TODAY + timedelta(days=days)
    after, expected = feasibility(attempts, deadline, overrides)["feasibility"]["after"], calendar(attempts, deadline, overrides)
    assert after == {"finish_date": expected["finish_date"], **expected["feasibility"]}


def test_time_kept_for_reviews_counts_in_both():
    reserved = {(TODAY + timedelta(days=i)).isoformat(): 1.0 for i in range(5)}
    deadline = TODAY + timedelta(days=9)
    after, expected = feasibility([], deadline, reserved=reserved)["feasibility"]["after"], calendar([], deadline, reserved=reserved)
    assert after == {"finish_date": expected["finish_date"], **expected["feasibility"]} and after["finish_date"] > feasibility([], deadline)["feasibility"]["after"]["finish_date"]


def test_a_rejected_reinstatement_takes_no_time():
    rejected = feasibility(misses("Linear Algebra"), TODAY + timedelta(days=7), {"Linear Algebra": "reject"})
    assert rejected["feasibility"]["after"] == rejected["feasibility"]["before"]


def test_the_two_routes_give_one_answer():
    with open("backend/prereqai_eval/benchmark/pdfs/mixtral.pdf", "rb") as handle:
        body = client.post("/api/prerequisites/analyze", files={"paper": ("m.pdf", handle, "application/pdf")}, data={"known": "Linear Algebra,Neural Networks"}).json()
    session = body["session_id"]
    try:
        for _ in range(3):
            question = client.get(f"/api/session/{session}/diagnostic/question", params={"concept": "Linear Algebra"}).json()
            answer = _lookup(question["question_id"])[2]["answer"]
            wrong = next(i for i, option in enumerate(question["options"]) if option != answer)
            client.post(f"/api/session/{session}/diagnostic/answer", json={"question_id": question["question_id"], "choice": wrong, "confidence": "high"})
        query = {"deadline": "2026-12-31", "today": "2026-12-22", "hours_per_day": 3}
        plan = client.get(f"/api/session/{session}/adaptive-plan", params=query).json()
        dates = client.get(f"/api/session/{session}/calendar", params=query).json()
        after = plan["feasibility"]["after"]
        assert after["status"] == dates["feasibility"]["status"] == "infeasible" and after["finish_date"] == dates["finish_date"]
        assert plan["hours_after"] == dates["remaining_hours"]
    finally:
        session_manager.delete(session)
