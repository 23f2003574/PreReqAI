"""A subject marked studied is a root cause like one called known (24 Dec 2026 audit task 6): struggling with Attention brings back an unproven, studied Linear Algebra before it."""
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
    monkeypatch.delenv("PREREQAI_PROFILE_DIR", raising=False)
    monkeypatch.setattr(mastery_model, "RAPID_GUESS_SECONDS", 0)
    return TestClient(app, base_url="http://localhost", raise_server_exceptions=False)


def _session(client, mark, subject="Linear Algebra"):
    with open(PDF, "rb") as handle:
        session = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]
    assert client.post(f"/api/prerequisites/sessions/{session}/{mark}", params={"concept": subject}).status_code == 200
    return session


def _answer(client, session, concept, right, n=3):
    for _ in range(n):
        question = client.get(f"/api/session/{session}/diagnostic/question", params={"concept": concept}).json()
        answer = question["options"].index(_lookup(question["question_id"])[2]["answer"])
        client.post(f"/api/session/{session}/diagnostic/answer", json={"question_id": question["question_id"], "choice": answer if right else (answer + 1) % len(question["options"]), "confidence": "high"})


@pytest.mark.parametrize("mark", ["known", "studied"])
def test_an_unproven_foundation_comes_back_whether_known_or_studied(client, mark):
    session = _session(client, mark)
    _answer(client, session, "Attention", right=False)
    body = client.get(f"/api/session/{session}/adaptive-plan").json()
    found = {a["concept"]: a for a in body["adjustments"]}
    assert found["Attention"]["action"] == "remediate"
    assert found["Linear Algebra"]["action"] == "reinstate" and found["Linear Algebra"]["adjusted_hours"] == 12
    order = [p["concept"] for p in body["plan"]]
    assert order.index("Linear Algebra") < order.index("Attention")
    assert ("studied" in found["Linear Algebra"]["reason"]) == (mark == "studied") and found["Linear Algebra"].get("studied", False) == (mark == "studied")


def test_the_studied_mark_is_kept_and_the_plan_file_renders(client):
    session = _session(client, "studied")
    _answer(client, session, "Attention", right=False)
    view = client.get(f"/api/session/{session}").json()
    assert "Linear Algebra" in (view.get("studied_concepts") or view.get("studied") or [p["concept"] for p in view["study_progress"]])
    text = client.get(f"/api/session/{session}/plan").text
    assert re.search(r"^- \[ \] \d+\. Linear Algebra", text, re.MULTILINE)


def test_a_demonstrated_studied_foundation_is_not_reinstated(client):
    session = _session(client, "studied")
    _answer(client, session, "Linear Algebra", right=True, n=4)
    _answer(client, session, "Attention", right=False)
    found = {a["concept"]: a["action"] for a in client.get(f"/api/session/{session}/adaptive-plan").json()["adjustments"]}
    assert found.get("Linear Algebra") != "reinstate"


def test_rejecting_the_reinstated_studied_foundation_removes_its_hours(client):
    session = _session(client, "studied")
    _answer(client, session, "Attention", right=False)
    assert client.post(f"/api/session/{session}/adaptive-plan/override", json={"concept": "Linear Algebra", "action": "reject"}).status_code == 200
    found = {a["concept"]: a for a in client.get(f"/api/session/{session}/adaptive-plan").json()["adjustments"]}
    assert found["Linear Algebra"]["adjusted_hours"] == 0.0 and found["Linear Algebra"]["overridden"]
