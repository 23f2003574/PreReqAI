"""POST /plan-start refuses a start date long before the session or years ahead (audit 26 Dec 2026): 1999-01-01 and 2126-01-01 were stored, so the calendar either reported
decades of missed days or scheduled nothing for a century."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from backend.main import app

pytestmark = pytest.mark.prereqai
PDF = "backend/prereqai_eval/benchmark/pdfs/chain-of-thought.pdf"


@pytest.fixture
def session(monkeypatch, tmp_path):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "sessions"))
    monkeypatch.delenv("PREREQAI_PROFILE_DIR", raising=False)
    client = TestClient(app, base_url="http://localhost")
    with open(PDF, "rb") as handle:
        found = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]
    return client, found


def _start(client, session_id, day=None):
    return client.post(f"/api/session/{session_id}/plan-start", params={"date": day} if day else None)


@pytest.mark.parametrize("day", ["1999-01-01", "2126-01-01"])
def test_a_start_far_outside_the_session_is_refused(session, day):
    client, session_id = session
    before = client.get(f"/api/session/{session_id}").json()["plan_start"]
    response = _start(client, session_id, day)
    assert response.status_code == 422 and "outside" in response.json()["error"]["message"]
    assert client.get(f"/api/session/{session_id}").json()["plan_start"] == before


def test_the_edges_of_the_range(session):
    client, session_id = session
    today = datetime.now(timezone.utc).date()
    assert _start(client, session_id, (today + timedelta(days=1827)).isoformat()).status_code == 200
    assert _start(client, session_id, (today + timedelta(days=1828)).isoformat()).status_code == 422
    assert _start(client, session_id, (today - timedelta(days=366)).isoformat()).status_code == 200
    assert _start(client, session_id, (today - timedelta(days=367)).isoformat()).status_code == 422


def test_today_next_month_and_no_date_are_accepted(session):
    client, session_id = session
    today = datetime.now(timezone.utc).date()
    for day in (today.isoformat(), (today + timedelta(days=31)).isoformat()):
        response = _start(client, session_id, day)
        assert response.status_code == 200 and response.json()["plan_start"] == day
    assert _start(client, session_id).json()["plan_start"] == today.isoformat()


def test_a_malformed_date_is_still_refused_as_before(session):
    client, session_id = session
    assert _start(client, session_id, "tomorrow").status_code == 422
