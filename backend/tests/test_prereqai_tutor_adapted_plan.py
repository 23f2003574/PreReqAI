"""The tutor's study and readiness answers and the session's next resources follow the adapted plan (audit 26 Dec 2026): with Neural Networks known but failed (planned again)
and the four other steps studied, the tutor said "You have studied every planned prerequisite; you are ready to read the paper." and next_resources was empty, while 31.8 h
of study were still planned."""
import pytest
from fastapi.testclient import TestClient

from backend import mastery_model
from backend.main import app
from backend.tutor.quiz_session import _lookup

pytestmark = pytest.mark.prereqai
PDF = "backend/prereqai_eval/benchmark/pdfs/mixtral.pdf"
BASE = ("Linear Algebra", "Attention", "Transformer", "Softmax")
STUDY = "What should I study before reading this paper?"
READY = "Am I ready to read the paper?"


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


def _study(client, session, *concepts):
    for concept in concepts:
        assert client.post(f"/api/prerequisites/sessions/{session}/studied", params={"concept": concept}).status_code == 200


@pytest.fixture
def reinstated(client):
    session = _analyse(client, known="Neural Networks")
    _fail(client, session, "Neural Networks")
    _study(client, session, *BASE)
    return session


def test_the_study_answer_lists_the_steps_still_planned(client, reinstated):
    answer = _ask(client, reinstated, STUDY)
    assert "Neural Networks" in answer and "ready to read" not in answer.lower()


def test_the_readiness_answer_says_not_ready(client, reinstated):
    answer = _ask(client, reinstated, READY)
    assert answer.startswith("You are not ready to read the paper yet.") and "of 5" in answer


def test_next_resources_lists_the_steps_still_planned(client, reinstated):
    concepts = [item["concept"] for item in client.get(f"/api/session/{reinstated}").json()["next_resources"]]
    assert "Neural Networks" in concepts and "Linear Algebra" in concepts


def test_a_fully_studied_adapted_plan_is_ready(client, reinstated):
    _study(client, reinstated, *[step["concept"] for step in client.get(f"/api/session/{reinstated}").json()["study_time"]["step_hours"] if step["concept"].startswith("Math: ")], "Neural Networks", "Linear Algebra")  # the paper's mathematics steps count in readiness too (25 Dec 2026)
    assert _ask(client, reinstated, READY).startswith("You are ready to read the paper.")
    assert client.get(f"/api/session/{reinstated}").json()["next_resources"] == []


def test_without_adaptation_the_answers_are_unchanged(client):
    session = _analyse(client)
    assert "Linear Algebra" in _ask(client, session, STUDY)
    assert _ask(client, session, READY).startswith("You are not ready to read the paper yet.")
    _study(client, session, *BASE, "Neural Networks", *[step["concept"] for step in client.get(f"/api/session/{session}").json()["study_time"]["step_hours"] if step["concept"].startswith("Math: ")])  # the paper's mathematics steps count in readiness too (25 Dec 2026)
    assert _ask(client, session, READY).startswith("You are ready to read the paper.")
    resources = client.get(f"/api/session/{session}").json()["next_resources"]
    assert resources == [] or all(item["url"] for item in resources)
