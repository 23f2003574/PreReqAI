"""The studied endpoints answer with the adapted plan (audit 26 Dec 2026): with Neural Networks known but failed (planned again for 15 h) and the four other steps marked studied,
POST /studied answered "Ready to Read", 4 of 4 and 4.8 h, while GET /api/session said not ready, 3 of 5 and 31.8 h. The web page shows the POST response, so it read Ready."""
import pytest
from fastapi.testclient import TestClient

from backend import mastery_model
from backend.main import app
from backend.tutor.quiz_session import _lookup

pytestmark = pytest.mark.prereqai
PDF = "backend/prereqai_eval/benchmark/pdfs/mixtral.pdf"
BASE = ("Linear Algebra", "Attention", "Transformer", "Softmax")
FIELDS = ("study_progress", "readiness", "study_time")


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


def _mark(client, session, concept, studied=True):
    response = client.request("POST" if studied else "DELETE", f"/api/prerequisites/sessions/{session}/studied", params={"concept": concept})
    assert response.status_code == 200
    return response.json()


def _view(client, session):
    view = client.get(f"/api/session/{session}").json()
    return {key: view[key] for key in FIELDS}


@pytest.fixture
def reinstated(client):
    session = _analyse(client, known="Neural Networks")
    _fail(client, session, "Neural Networks")
    return session


def test_the_post_response_is_the_adapted_view(client, reinstated):
    for concept in BASE:
        body = _mark(client, reinstated, concept)
    assert {key: body[key] for key in FIELDS} == _view(client, reinstated)
    assert body["readiness"]["ready_to_read"] is False and body["readiness"]["status"] == "Preparation Required"
    assert (body["readiness"]["completed_concepts"], body["readiness"]["total_concepts"]) == (3, 8)
    assert body["study_time"]["remaining_hours"] == 31.8


def test_the_delete_response_is_the_adapted_view(client, reinstated):
    for concept in BASE:
        _mark(client, reinstated, concept)
    body = _mark(client, reinstated, "Softmax", studied=False)
    assert {key: body[key] for key in FIELDS} == _view(client, reinstated)
    assert body["readiness"]["ready_to_read"] is False and len(body["study_progress"]) == 8


def test_both_report_ready_once_the_reinstated_step_is_studied(client, reinstated):
    for concept in (*[step["concept"] for step in client.get(f"/api/session/{reinstated}").json()["study_time"]["step_hours"] if step["concept"].startswith("Math: ")], "Neural Networks", *BASE):  # the paper's mathematics steps count in readiness too (25 Dec 2026)
        body = _mark(client, reinstated, concept)
    assert body["readiness"]["ready_to_read"] is True
    assert {key: body[key] for key in FIELDS} == _view(client, reinstated)


def test_a_session_without_adaptation_answers_as_before(client):
    session = _analyse(client)
    body = _mark(client, session, "Softmax")
    assert {key: body[key] for key in FIELDS} == _view(client, session)
    assert body["readiness"]["ready_to_read"] is False and any(item["concept"] == "Softmax" and item["completed"] for item in body["study_progress"])
