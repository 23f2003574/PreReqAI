"""The paper's mathematics steps can be marked studied and count in readiness (audit 28 Dec 2026): with Mixtral's five concepts marked studied the session read "Ready to Read" and
the tutor said no preparation time was left, while study_time still had 4.8 h of "Math: ..." steps the plan schedules; marking a Math step answered 422."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app

pytestmark = pytest.mark.prereqai

CONCEPTS = ["Linear Algebra", "Neural Networks", "Attention", "Transformer", "Softmax"]


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path))
    monkeypatch.delenv("PREREQAI_PROFILE_DIR", raising=False)
    client = TestClient(app, base_url="http://localhost")
    with open("backend/prereqai_eval/benchmark/pdfs/mixtral.pdf", "rb") as handle:
        sid = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]
    mark = lambda concept: client.post(f"/api/prerequisites/sessions/{sid}/studied", params={"concept": concept})  # noqa: E731
    ask = lambda q: client.post(f"/api/session/{sid}/question", json={"question": q}).json()["responses"][0]["answer"]  # noqa: E731
    view = lambda: client.get(f"/api/session/{sid}").json()  # noqa: E731
    return client, sid, mark, ask, view


def test_concepts_alone_leave_the_maths_steps_to_do(session):
    _, _, mark, ask, view = session
    maths = [step["concept"] for step in view()["study_time"]["step_hours"] if step["concept"].startswith("Math: ")]
    assert maths
    for concept in CONCEPTS:
        assert mark(concept).status_code == 200
    state = view()
    assert state["readiness"]["ready_to_read"] is False and state["readiness"]["total_concepts"] == len(CONCEPTS) + len(maths)
    assert state["study_time"]["remaining_hours"] > 0
    assert ask("How long will it take me to study this paper?").startswith(f"Plan about {state['study_time']['remaining_hours']:g} hours")
    assert maths[0] in ask("What should I study next?")
    assert "not ready" in ask("Am I ready to read the paper?")


def test_marking_every_maths_step_makes_the_paper_ready(session):
    client, sid, mark, ask, view = session
    maths = [step["concept"] for step in view()["study_time"]["step_hours"] if step["concept"].startswith("Math: ")]
    for concept in CONCEPTS + maths[:-1]:
        mark(concept)
    response = mark(maths[-1])
    assert response.status_code == 200 and response.json()["readiness"]["ready_to_read"] is True
    assert view()["study_time"]["remaining_hours"] == 0
    assert ask("How long will it take me to study this paper?").startswith("You have studied every planned prerequisite")
    plan = client.get(f"/api/session/{sid}/plan").text
    assert "- [ ]" not in plan


def test_unmarking_and_unknown_steps(session):
    client, sid, mark, _, view = session
    maths = [step["concept"] for step in view()["study_time"]["step_hours"] if step["concept"].startswith("Math: ")]
    for concept in CONCEPTS + maths:
        mark(concept)
    assert client.delete(f"/api/prerequisites/sessions/{sid}/studied", params={"concept": maths[0]}).json()["readiness"]["ready_to_read"] is False
    assert mark("Math: Quantum field theory").status_code == 422
    assert mark("Calculus of variations").status_code == 422
