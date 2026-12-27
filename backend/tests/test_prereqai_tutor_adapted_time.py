"""The tutor's time answers follow the adapted plan (audit 27 Dec 2026): with Neural Networks known but failed (planned again), the session view gave 51.8 h remaining while
"How long will it take me to finish the plan?" said about 47.0 h (base days, no mathematics steps) and "How long does Neural Networks take?" said no study time was needed."""
import re

import pytest
from fastapi.testclient import TestClient

from backend import mastery_model
from backend.main import app
from backend.tutor.quiz_session import _lookup

pytestmark = pytest.mark.prereqai
PDF = "backend/prereqai_eval/benchmark/pdfs/mixtral.pdf"
PLAN = "How long will it take me to finish the plan?"


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "sessions"))
    monkeypatch.delenv("PREREQAI_PROFILE_DIR", raising=False)
    monkeypatch.setattr(mastery_model, "RAPID_GUESS_SECONDS", 0)
    return TestClient(app, base_url="http://localhost")


def _analyse(client, **data):
    with open(PDF, "rb") as handle:
        return client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}, data=data).json()["session_id"]


def _fail(client, session, concept):
    for _ in range(3):
        question = client.get(f"/api/session/{session}/diagnostic/question", params={"concept": concept}).json()
        right = _lookup(question["question_id"])[2]["answer"]
        wrong = next(i for i, option in enumerate(question["options"]) if option != right)
        client.post(f"/api/session/{session}/diagnostic/answer", json={"question_id": question["question_id"], "choice": wrong, "confidence": "high"})


def _ask(client, session, question):
    return client.post(f"/api/session/{session}/question", json={"question": question}).json()["responses"][0]["answer"]


@pytest.fixture
def reinstated(client):
    session = _analyse(client, known="Neural Networks")
    _fail(client, session, "Neural Networks")
    return session


def _hours(answer):
    return float(re.search(r"Plan about ([\d.]+) hours", answer).group(1))


def test_the_plan_hours_match_the_session_view(client, reinstated):
    view = client.get(f"/api/session/{reinstated}").json()["study_time"]
    answer = _ask(client, reinstated, PLAN)
    assert _hours(answer) == pytest.approx(view["remaining_hours"]) and f"roughly {view['recommended_days']} days" in answer


def test_the_planned_again_subject_has_its_hours(client, reinstated):
    answer = _ask(client, reinstated, "How long does Neural Networks take?")
    assert answer.startswith("Neural Networks: about 15") and "planned again" in answer and "no study time" not in answer


def test_studying_lowers_the_hours_and_finishing_leaves_none(client, reinstated):
    before = _hours(_ask(client, reinstated, PLAN))
    client.post(f"/api/prerequisites/sessions/{reinstated}/studied", params={"concept": "Neural Networks"})
    after = _ask(client, reinstated, PLAN)
    assert _hours(after) == pytest.approx(client.get(f"/api/session/{reinstated}").json()["study_time"]["remaining_hours"]) and _hours(after) < before
    for concept in ("Linear Algebra", "Attention", "Transformer", "Softmax"):
        client.post(f"/api/prerequisites/sessions/{reinstated}/studied", params={"concept": concept})
    assert _hours(_ask(client, reinstated, PLAN)) > 0  # the mathematics steps are still to study (25 Dec 2026)
    for concept in [step["concept"] for step in client.get(f"/api/session/{reinstated}").json()["study_time"]["step_hours"] if step["concept"].startswith("Math: ")]:
        client.post(f"/api/prerequisites/sessions/{reinstated}/studied", params={"concept": concept})
    assert _ask(client, reinstated, PLAN) == "You have studied every planned prerequisite; no preparation time is left."


def test_an_unadapted_session_keeps_its_answers(client):
    session = _analyse(client)
    # 51.8 h, not the 47 h this test pinned before 28 Dec 2026: the 47 h left out the 4.8 h of mathematics steps the session view counts (audit 28 Dec, task N1)
    assert _ask(client, session, PLAN) == "Plan about 51.8 hours of preparation, roughly 18 days at 2.9 hours a day."
    assert _ask(client, session, "How long does Attention take?") == "Attention: about 8 hours of study."
