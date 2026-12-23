"""Every workload figure follows the adapted plan (24 Dec 2026 audit task 2): the session view's study_time, the personalised plan's workload and the plan file's daily schedule used the plan before
the learner's assessed answers changed it, while the calendar and the plan file's header used the adapted one."""
import re

import pytest
from fastapi.testclient import TestClient

from backend import mastery_model
from backend.main import app
from backend.tutor.quiz_session import _lookup

pytestmark = pytest.mark.prereqai
PDF = "backend/prereqai_eval/benchmark/pdfs/mixtral.pdf"


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path / "profiles"))  # a learner profile, as the page uses, so the personalised plan is built
    monkeypatch.setattr(mastery_model, "RAPID_GUESS_SECONDS", 0)
    return TestClient(app, base_url="http://localhost")


def _session(client, mark=None, subject=None):
    with open(PDF, "rb") as handle:
        session = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]
    if mark:
        client.post(f"/api/prerequisites/sessions/{session}/{mark}", params={"concept": subject})
    return session


def _answer(client, session, concept, right, n=3):
    for _ in range(n):
        question = client.get(f"/api/session/{session}/diagnostic/question", params={"concept": concept}).json()
        answer = question["options"].index(_lookup(question["question_id"])[2]["answer"])
        client.post(f"/api/session/{session}/diagnostic/answer", json={"question_id": question["question_id"], "choice": answer if right else (answer + 1) % len(question["options"]), "confidence": "high"})


def _figures(client, session):
    view = client.get(f"/api/session/{session}").json()
    calendar = client.get(f"/api/session/{session}/calendar").json()
    text = client.get(f"/api/session/{session}/plan").text
    scheduled = round(sum(item.get("hours", 0) for day in calendar["days"] for item in day.get("items", [])), 1)  # (the days' items are rounded to 0.01 h each)
    left = float(re.search(r"about ([\d.]+)h left", text).group(1))
    days = int(re.search(r"Daily schedule \([\d.]+h per day, (\d+) days?\)", text).group(1))
    return view, scheduled, len(calendar["days"]), left, days


def _agree(client, session):
    view, scheduled, calendar_days, left, days = _figures(client, session)
    assert view["study_time"]["remaining_hours"] == scheduled == left
    assert view["personalised_plan"]["workload"]["remaining_hours"] == scheduled
    assert view["study_time"]["recommended_days"] == days == calendar_days == len(view["study_time"]["schedule"])
    assert round(sum(day["hours"] for day in view["study_time"]["schedule"]), 1) == scheduled
    return view, scheduled


def test_remediation_adds_hours_everywhere(client):
    session = _session(client)
    _answer(client, session, "Transformer", right=False)
    view, scheduled = _agree(client, session)
    assert scheduled == 56.8 and view["study_time"]["unadapted_hours"] == 51.8


def test_compression_removes_hours_everywhere(client):
    session = _session(client)
    _answer(client, session, "Attention", right=True, n=3)
    adapted = client.get(f"/api/session/{session}/adaptive-plan").json()["hours_after"]
    _, scheduled = _agree(client, session)
    assert scheduled == adapted


@pytest.mark.parametrize("mark", ["known", "studied"])
def test_a_reinstated_subject_counts_everywhere(client, mark):
    session = _session(client, mark, "Attention")
    _answer(client, session, "Attention", right=False)
    _, scheduled = _agree(client, session)
    assert scheduled == 51.8


def test_rejecting_a_reinstatement_takes_its_hours_out_everywhere(client):
    session = _session(client, "studied", "Attention")
    _answer(client, session, "Attention", right=False)
    client.post(f"/api/session/{session}/adaptive-plan/override", json={"concept": "Attention", "action": "reject"})
    view = client.get(f"/api/session/{session}").json()
    assert view["study_time"]["remaining_hours"] == view["personalised_plan"]["workload"]["remaining_hours"] == 43.8


def test_without_answers_the_stored_figures_stand(client):
    session = _session(client)
    view = client.get(f"/api/session/{session}").json()
    assert "unadapted_hours" not in view["study_time"] and view["study_time"]["total_hours"] == 51.8
