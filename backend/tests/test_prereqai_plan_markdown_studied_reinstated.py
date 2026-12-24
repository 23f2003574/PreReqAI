"""A known subject that failed answers planned again, and that the learner then marked studied, stays a ticked step of the plan file (audit 26 Dec 2026): the file said
"0 of 4 studied" and listed Neural Networks under "Already known" while the session view counted 1 of 5 steps completed."""
import re

import pytest
from fastapi.testclient import TestClient

from backend import adaptive_plan, mastery_model
from backend.main import app
from backend.session import session_manager
from backend.study_plan_markdown import known_from_plan, studied_from_plan
from backend.tutor.quiz_session import _lookup

pytestmark = pytest.mark.prereqai
PDF = "backend/prereqai_eval/benchmark/pdfs/mixtral.pdf"


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "sessions"))
    monkeypatch.delenv("PREREQAI_PROFILE_DIR", raising=False)
    monkeypatch.setattr(mastery_model, "RAPID_GUESS_SECONDS", 0)
    return TestClient(app, base_url="http://localhost")


def _analyse(client, resume=None, **data):
    with open(PDF, "rb") as handle:
        files = {"paper": ("p.pdf", handle, "application/pdf"), **({"resume": ("plan.md", resume.encode(), "text/markdown")} if resume else {})}
        return client.post("/api/prerequisites/analyze", files=files, data=data).json()["session_id"]


def _fail(client, session, concept):
    for _ in range(3):
        question = client.get(f"/api/session/{session}/diagnostic/question", params={"concept": concept}).json()
        right = _lookup(question["question_id"])[2]["answer"]
        wrong = next(i for i, option in enumerate(question["options"]) if option != right)
        client.post(f"/api/session/{session}/diagnostic/answer", json={"question_id": question["question_id"], "choice": wrong, "confidence": "high"})


@pytest.fixture
def studied_again(client):
    session = _analyse(client, known=["Neural Networks", "Softmax"])
    _fail(client, session, "Neural Networks")
    assert client.post(f"/api/prerequisites/sessions/{session}/studied", params={"concept": "Neural Networks"}).status_code == 200
    return session


def test_the_plan_file_counts_and_ticks_the_studied_step(client, studied_again):
    plan = client.get(f"/api/session/{studied_again}/plan").text
    view = client.get(f"/api/session/{studied_again}").json()
    ticked, total = map(int, re.search(r"^(\d+) of (\d+) studied", plan, re.MULTILINE).groups())
    assert (ticked, total) == (sum(item["completed"] for item in view["study_progress"]), len(view["study_progress"])) == (1, 4)
    assert "Neural Networks" in studied_from_plan(plan)
    assert "Neural Networks" not in known_from_plan(plan)


def test_the_studied_step_takes_no_more_hours(client, studied_again):
    report = adaptive_plan.session_report(session_manager.get(studied_again))
    step = next(s for s in report["learning_plan"] if s["concept"] == "Neural Networks")
    assert step["reinstated"] and step["studied"]
    left = sum(s["estimated_hours"] for s in report["learning_plan"] if not s.get("studied") and not s.get("skipped"))
    assert client.get(f"/api/session/{studied_again}").json()["study_time"]["remaining_hours"] <= round(left, 1) + 5.0  # mathematics steps aside
    assert "~15.0h" in client.get(f"/api/session/{studied_again}/plan").text


def test_resuming_keeps_the_step_studied(client, studied_again):
    resumed = _analyse(client, client.get(f"/api/session/{studied_again}/plan").text)
    progress = {item["concept"]: item["completed"] for item in client.get(f"/api/session/{resumed}").json()["study_progress"]}
    assert progress.get("Neural Networks") is True


def test_a_known_subject_never_planned_again_stays_on_the_known_line(client, studied_again):
    plan = client.get(f"/api/session/{studied_again}/plan").text
    assert known_from_plan(plan) == ["Softmax"]
