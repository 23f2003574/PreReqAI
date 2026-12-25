"""The tutor's time and next-step answers count the mathematics steps the session view counts (audit 28 Dec 2026): a fresh Mixtral session's view gave 51.8 h while the tutor said
47 h and listed no "Math:" step, then said 51.8 h once a diagnostic adapted the plan, though the plan had not changed."""
import re

import pytest
from fastapi.testclient import TestClient

from backend.main import app

pytestmark = pytest.mark.prereqai


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path / "profiles"))
    return TestClient(app, base_url="http://localhost")


def _analyse(client, name):
    with open(f"backend/prereqai_eval/benchmark/pdfs/{name}.pdf", "rb") as handle:
        return client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]


def _ask(client, session, question):
    return client.post(f"/api/session/{session}/question", json={"question": question}).json()["responses"][0]["answer"]


def test_a_fresh_session_counts_its_mathematics_steps(client):
    session = _analyse(client, "mixtral")
    total = client.get(f"/api/session/{session}").json()["study_time"]["total_hours"]
    answer = _ask(client, session, "How long will it take me to study this paper?")
    assert float(re.search(r"about ([\d.]+) hours", answer).group(1)) == pytest.approx(total) and total > 47
    assert "Math:" in _ask(client, session, "What should I study next?")


def test_a_finished_plan_still_has_nothing_left(client):
    session = _analyse(client, "mixtral")
    for concept in ("Linear Algebra", "Neural Networks", "Attention", "Transformer", "Softmax", *[step["concept"] for step in client.get(f"/api/session/{session}").json()["study_time"]["step_hours"] if step["concept"].startswith("Math: ")]):  # the paper's mathematics steps count in readiness too (25 Dec 2026)
        client.post(f"/api/prerequisites/sessions/{session}/studied", params={"concept": concept})
    assert _ask(client, session, "How long will it take me to study this paper?") == "You have studied every planned prerequisite; no preparation time is left."


def test_hours_match_the_session_view_for_another_paper(client):
    session = _analyse(client, "chain-of-thought")
    view = client.get(f"/api/session/{session}").json()["study_time"]
    answer = _ask(client, session, "How long will it take me to study this paper?")
    assert float(re.search(r"about ([\d.]+) hours", answer).group(1)) == pytest.approx(view["remaining_hours"])
