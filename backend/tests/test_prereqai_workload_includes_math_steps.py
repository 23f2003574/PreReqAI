"""Every workload figure counts the paper's mathematics steps, as the calendar always has: study_time, the plan file, the personalised workload and the page's step hours agree with
the calendar (23 Dec 2026; DPO said 71 h in the plan and 86.6 h on the calendar)."""
import re

import pytest
from fastapi.testclient import TestClient

from backend import math_plan
from backend.main import app
from backend.platform import platform
from backend.prerequisites.personalised_plan import build_plan
from backend.session import session_manager

pytestmark = pytest.mark.prereqai
client = TestClient(app, base_url="http://localhost")
PAPERS = "backend/prereqai_eval/benchmark/pdfs/"


@pytest.fixture(scope="module", params=["dpo", "mixtral"])
def sid(request, tmp_path_factory):
    patch = pytest.MonkeyPatch()
    patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
    session_manager.sessions.clear()
    yield platform.analyze(PAPERS + request.param + ".pdf")["session_id"]
    session_manager.sessions.clear()
    patch.undo()


def calendar_hours(sid):
    body = client.get(f"/api/session/{sid}/calendar").json()
    return round(sum(item["hours"] for day in body["days"] for item in day.get("items", [])), 2)


def test_the_report_has_mathematics_steps(sid):
    assert session_manager.get(sid).report["math_plan"], "the benchmark papers have mathematics steps"


def test_study_time_counts_the_mathematics_steps(sid):
    report = session_manager.get(sid).report
    expected = round(sum(s["estimated_hours"] for s in report["learning_plan"]) + sum(s["estimated_hours"] for s in report["math_plan"]), 2)
    time = report["study_time"]
    assert time["total_hours"] == expected == calendar_hours(sid) and time["remaining_hours"] == expected and time["completed_hours"] == 0
    assert round(sum(day["hours"] for day in time["schedule"]), 2) == expected
    assert {s["concept"] for s in report["math_plan"]} <= {item["concept"] for item in time["step_hours"]}


def test_the_schedule_and_the_calendar_take_the_same_number_of_days(sid):
    body = client.get(f"/api/session/{sid}/calendar").json()
    assert session_manager.get(sid).report["study_time"]["recommended_days"] == len(body["days"])


def test_the_plan_file_states_the_calendars_hours(sid):
    text = client.get(f"/api/session/{sid}/plan").text
    left = float(re.search(r"about ([\d.]+)h left", text).group(1))
    assert left == calendar_hours(sid) and "of it mathematics" in text


def test_the_personalised_workload_includes_mathematics(sid):
    session = session_manager.get(sid)
    workload = build_plan(session.paper)["workload"]
    maths = round(sum(s["estimated_hours"] for s in session.report["math_plan"]), 2)
    assert workload["math_hours"] == maths and workload["remaining_hours"] == calendar_hours(sid)
    assert workload["without_your_knowledge_hours"] >= workload["remaining_hours"]


def test_paper_steps_match_the_reports_math_plan(sid):
    session = session_manager.get(sid)
    assert [s["concept"] for s in math_plan.paper_steps(session.paper)] == [s["concept"] for s in session.report["math_plan"]]
