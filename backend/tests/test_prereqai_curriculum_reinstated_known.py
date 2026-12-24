"""A subject the learner called known in one paper's analysis, but whose assessed answers then planned it again, is scheduled by the curriculum (audit 24 Dec 2026): Neural Networks,
known in the Mixtral session and failed three times there (reinstated for 15 h), was still excluded as "marked known in the analysis of 'Mixtral of Experts'"."""
import pytest
from fastapi.testclient import TestClient

from backend import mastery_model
from backend.curriculum import build_curriculum
from backend.main import app
from backend.session import session_manager
from backend.tutor.quiz_session import _lookup

pytestmark = pytest.mark.prereqai
PDFS = "backend/prereqai_eval/benchmark/pdfs/{}.pdf"


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "sessions"))
    monkeypatch.delenv("PREREQAI_PROFILE_DIR", raising=False)
    monkeypatch.setattr(mastery_model, "RAPID_GUESS_SECONDS", 0)
    return TestClient(app, base_url="http://localhost")


def _analyse(client, name):
    with open(PDFS.format(name), "rb") as handle:
        return client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]


def _fail(client, session, concept, times=3):
    for _ in range(times):
        question = client.get(f"/api/session/{session}/diagnostic/question", params={"concept": concept}).json()
        right = _lookup(question["question_id"])[2]["answer"]
        wrong = next(i for i, option in enumerate(question["options"]) if option != right)
        client.post(f"/api/session/{session}/diagnostic/answer", json={"question_id": question["question_id"], "choice": wrong, "confidence": "high"})


def _curriculum(client, *sessions):
    return client.post("/api/curriculum", json={"session_ids": list(sessions), "today": "2026-12-24"}).json()


@pytest.fixture
def known_then_failed(client):
    mixtral, dpo = _analyse(client, "mixtral"), _analyse(client, "dpo")
    assert client.post(f"/api/prerequisites/sessions/{mixtral}/known", params={"concept": "Neural Networks"}).status_code == 200
    _fail(client, mixtral, "Neural Networks")
    adjustments = client.get(f"/api/session/{mixtral}/adaptive-plan").json()["adjustments"]
    assert ("Neural Networks", "reinstate", 15) in {(a["concept"], a["action"], a["adjusted_hours"]) for a in adjustments}
    return mixtral, dpo


def test_a_reinstated_known_subject_is_scheduled_not_excluded(client, known_then_failed):
    found = _curriculum(client, *known_then_failed)
    assert "Neural Networks" not in {e["concept"] for e in found["excluded"]}
    hours = {s["concept"]: s["hours"] for s in found["steps"]}
    assert hours.get("Neural Networks") == 15


def test_the_unadapted_curriculum_still_leaves_the_known_subject_out(client, known_then_failed):
    sessions = [session_manager.get(s) for s in known_then_failed]
    found = build_curriculum(sessions, adapted=False)
    assert "Neural Networks" not in [s["concept"] for s in found["steps"]]
    assert "marked known in the analysis of 'Mixtral of Experts'" in {e["concept"]: e for e in found["excluded"]}["Neural Networks"]["reason"]


def test_a_known_subject_that_was_not_failed_stays_excluded_with_its_reason(client):
    mixtral, dpo = _analyse(client, "mixtral"), _analyse(client, "dpo")
    client.post(f"/api/prerequisites/sessions/{mixtral}/known", params={"concept": "Neural Networks"})
    _fail(client, mixtral, "Softmax")  # another subject's failures plan Softmax again, not the known one
    found = _curriculum(client, mixtral, dpo)
    excluded = {e["concept"]: e["reason"] for e in found["excluded"]}
    assert "marked known in the analysis of 'Mixtral of Experts'" in excluded["Neural Networks"]
    assert "Neural Networks" not in [s["concept"] for s in found["steps"]]
