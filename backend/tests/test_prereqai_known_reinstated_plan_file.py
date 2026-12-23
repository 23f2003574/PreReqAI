"""A subject the learner called known, then failed, is planned again (24 Dec 2026 audit task 1): GET /plan used to fail with HTTP 500 because the reinstated step had no number."""
import re

import pytest
from fastapi.testclient import TestClient

from backend import adaptive_plan, mastery_model
from backend.main import app
from backend.session import session_manager
from backend.study_plan_markdown import plan_markdown
from backend.tutor.quiz_session import _lookup

pytestmark = pytest.mark.prereqai
PDF = "backend/prereqai_eval/benchmark/pdfs/mixtral.pdf"


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "sessions"))
    monkeypatch.delenv("PREREQAI_PROFILE_DIR", raising=False)
    monkeypatch.setattr(mastery_model, "RAPID_GUESS_SECONDS", 0)
    return TestClient(app, base_url="http://localhost", raise_server_exceptions=False)


def _known_then_failed(client):
    with open(PDF, "rb") as handle:
        session = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]
    assert client.post(f"/api/prerequisites/sessions/{session}/known", params={"concept": "Attention"}).status_code == 200
    for _ in range(3):
        question = client.get(f"/api/session/{session}/diagnostic/question", params={"concept": "Attention"}).json()
        right = _lookup(question["question_id"])[2]["answer"]
        wrong = next(i for i, option in enumerate(question["options"]) if option != right)
        client.post(f"/api/session/{session}/diagnostic/answer", json={"question_id": question["question_id"], "choice": wrong, "confidence": "high"})
    return session


def test_the_plan_file_lists_a_reinstated_known_subject_as_a_numbered_open_step(client):
    session = _known_then_failed(client)
    adjustments = client.get(f"/api/session/{session}/adaptive-plan").json()["adjustments"]
    assert ("Attention", "reinstate") in {(a["concept"], a["action"]) for a in adjustments}
    response = client.get(f"/api/session/{session}/plan")
    assert response.status_code == 200
    step = re.search(r"^- \[ \] (\d+)\. Attention \(~8(?:\.0)?h\)", response.text, re.MULTILINE)
    assert step, response.text
    numbers = [int(n) for n in re.findall(r"^- \[[ x]\] (\d+)\.", response.text, re.MULTILINE)]
    assert numbers == list(range(1, len(numbers) + 1))
    assert "you said you know this" in response.text


def test_the_adapted_report_numbers_every_step_and_renders(client):
    session = _known_then_failed(client)
    report = adaptive_plan.session_report(session_manager.get(session))
    assert [s["step"] for s in report["learning_plan"]] == list(range(1, len(report["learning_plan"]) + 1))
    assert "Attention" in plan_markdown(report)


def test_plan_markdown_numbers_by_position_when_a_step_has_no_number():
    report = {"paper": {"title": "T"}, "learning_plan": [{"concept": "A", "estimated_hours": 1}, {"concept": "B", "estimated_hours": 2, "reinstated": True, "reason": "you failed it"}]}
    text = plan_markdown(report)
    assert "- [ ] 1. A (~1h)" in text and "- [ ] 2. B (~2h)" in text and "Planned again: you failed it" in text
