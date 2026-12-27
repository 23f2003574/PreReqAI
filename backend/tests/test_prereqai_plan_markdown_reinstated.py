"""A subject the learner called known but then failed is planned again, so the plan file must not also list it as "Already known" (audit 24 Dec 2026): the file said both
"Already known: Attention" and "2. Attention (~8.0h) ... Planned again", and resuming from it marked Attention known again, dropping 8 h (51.8 h became 43.8 h)."""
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


def _analyse(client, resume=None):
    with open(PDF, "rb") as handle:
        files = {"paper": ("p.pdf", handle, "application/pdf"), **({"resume": ("plan.md", resume.encode(), "text/markdown")} if resume else {})}
        return client.post("/api/prerequisites/analyze", files=files).json()["session_id"]


def _fail(client, session, concept):
    for _ in range(3):
        question = client.get(f"/api/session/{session}/diagnostic/question", params={"concept": concept}).json()
        right = _lookup(question["question_id"])[2]["answer"]
        wrong = next(i for i, option in enumerate(question["options"]) if option != right)
        client.post(f"/api/session/{session}/diagnostic/answer", json={"question_id": question["question_id"], "choice": wrong, "confidence": "high"})


def _hours(client, session):
    return client.get(f"/api/session/{session}").json()["study_time"]["total_hours"]


def _steps(client, session):  # the adapted plan the calendar and the plan file schedule
    return [s["concept"] for s in adaptive_plan.session_report(session_manager.get(session))["learning_plan"] if not s.get("skipped")]


@pytest.fixture
def known_then_failed(client):
    session = _analyse(client)
    full = _hours(client, session)
    for concept in ("Attention", "Softmax"):
        assert client.post(f"/api/prerequisites/sessions/{session}/known", params={"concept": concept}).status_code == 200
    _fail(client, session, "Attention")
    return session, full


def test_a_reinstated_subject_is_not_listed_as_known(client, known_then_failed):
    session, _ = known_then_failed
    plan = client.get(f"/api/session/{session}/plan").text
    assert "Attention" not in known_from_plan(plan)
    assert "Planned again:" in plan and any(line.lstrip("- [ ]0123456789.").startswith("Attention (") for line in plan.splitlines())


def test_a_known_subject_that_was_not_failed_is_still_listed_and_excluded_on_resume(client, known_then_failed):
    session, _ = known_then_failed
    plan = client.get(f"/api/session/{session}/plan").text
    assert known_from_plan(plan) == ["Softmax"]
    resumed = _analyse(client, plan)
    assert "Softmax" not in _steps(client, resumed)


def test_resuming_keeps_the_reinstated_step_and_its_hours(client, known_then_failed):
    session, _ = known_then_failed
    before = _hours(client, session)
    resumed = _analyse(client, client.get(f"/api/session/{session}/plan").text)
    assert "Attention" in _steps(client, resumed)
    assert _hours(client, resumed) == before


def test_an_older_plan_file_with_a_known_line_still_resumes():
    old = "# Study plan: Mixtral of Experts\n\nAlready known: Attention; Softmax\n\n- [x] 1. Linear Algebra (~12h)\n- [ ] 2. Transformer (~8h)\n"
    assert known_from_plan(old) == ["Attention", "Softmax"] and studied_from_plan(old) == ["Linear Algebra"]
