"""A plan that starts later is laid out from its start (24 Dec 2026 audit task 3): POST /plan-start accepted a future date, but the calendar, the ICS file and the deadline check started today
and the command line refused a plan file that recorded it."""
from datetime import date

import pytest
from fastapi.testclient import TestClient

from backend import study_calendar
from backend.main import app

pytestmark = pytest.mark.prereqai
PDF = "backend/prereqai_eval/benchmark/pdfs/mixtral.pdf"


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "sessions"))
    monkeypatch.delenv("PREREQAI_PROFILE_DIR", raising=False)
    return TestClient(app, base_url="http://localhost")


@pytest.fixture
def session(client):
    with open(PDF, "rb") as handle:
        sid = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]
    assert client.post(f"/api/session/{sid}/plan-start", params={"date": "2030-01-01"}).json()["plan_start"] == "2030-01-01"
    return sid


def test_the_calendar_and_ics_start_on_the_plan_start(client, session):
    calendar = client.get(f"/api/session/{session}/calendar", params={"today": "2026-12-23"}).json()
    assert calendar["plan_start"] == "2030-01-01" and calendar["days"][0]["date"] == "2030-01-01" and calendar["missed_sessions"] == []
    assert calendar["finish_date"] > "2030-01-01" and calendar["today"] == "2026-12-23"
    ics = client.get(f"/api/session/{session}/calendar.ics", params={"today": "2026-12-23"}).text
    starts = [line for line in ics.splitlines() if line.startswith("DTSTART")]
    assert starts and min(starts) >= "DTSTART:20300101"


def test_the_deadline_is_checked_from_the_plan_start(client, session):
    calendar = client.get(f"/api/session/{session}/calendar", params={"today": "2026-12-23", "deadline": "2030-01-10"}).json()
    assert calendar["feasibility"]["status"] == "infeasible"
    later = client.get(f"/api/session/{session}/calendar", params={"today": "2026-12-23", "deadline": "2030-03-01"}).json()
    assert later["feasibility"]["status"] == "achievable"
    adaptive = client.get(f"/api/session/{session}/adaptive-plan", params={"today": "2026-12-23", "deadline": "2030-01-10"}).json()
    assert adaptive["feasibility"]["before"]["status"] == "infeasible" and adaptive["feasibility"]["before"]["finish_date"] == calendar["finish_date"]


def test_the_command_line_resumes_a_plan_file_with_a_later_start(client, session, tmp_path, capsys):
    from backend.cli import main

    plan = tmp_path / "plan.md"
    plan.write_text(client.get(f"/api/session/{session}/plan").text, encoding="utf-8")
    ics = tmp_path / "plan.ics"
    main(["prerequisites", "analyze", PDF, "--resume", str(plan), "--deadline", "2030-03-01", "--ics-file", str(ics)])
    out = capsys.readouterr()
    assert "cannot build the study calendar" not in out.out + out.err
    assert "DTSTART:2030010" in ics.read_text(encoding="utf-8")


def test_past_starts_and_bad_dates_still_behave_as_before():
    step = [type("S", (), {"concept": "A", "estimated_hours": 6.0})()]
    past = study_calendar.build_calendar(step, {}, 3.0, date(2026, 12, 23), start=date(2026, 12, 20))
    assert past["days"][0]["date"] == "2026-12-23" and past["missed_sessions"]
    with pytest.raises(study_calendar.CalendarError):
        study_calendar.build_calendar(step, {}, 3.0, date(2026, 12, 23), deadline=date(2026, 12, 1))
