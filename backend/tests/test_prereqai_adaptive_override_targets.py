"""Every change the adaptive plan offers to reverse can be reversed and brought back: steps of the plan, subjects planned again, root causes and mathematics steps. Anything else is refused."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.platform import platform
from backend.session import session_manager

pytestmark = pytest.mark.prereqai
client = TestClient(app, base_url="http://localhost")
MIXTRAL = "backend/prereqai_eval/benchmark/pdfs/mixtral.pdf"


@pytest.fixture
def sid(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path))
    session_manager.sessions.clear()
    yield platform.analyze(MIXTRAL, known=["Linear Algebra", "Neural Networks"])["session_id"]
    session_manager.sessions.clear()


def record(sid, concept, correct, n=3, confidence="high", days=()):
    session = session_manager.get(sid)
    for i in range(n):
        session.quiz_attempts.append({"graded": True, "concept": concept, "correct": correct, "confidence": confidence, "question_id": f"{concept}:{i % 3 + 1}", **({"at": days[i % len(days)]} if days else {})})
    session_manager.save(session)


def plan(sid):
    return client.get(f"/api/session/{sid}/adaptive-plan").json()


def change(sid, concept):
    return next((a for a in plan(sid)["adjustments"] if a["concept"] == concept), None)


def override(sid, concept, action):
    return client.post(f"/api/session/{sid}/adaptive-plan/override", json={"concept": concept, "action": action})


def test_every_advertised_change_can_be_rejected_and_restored(sid):
    record(sid, "Neural Networks", False)  # called known, failed: planned again, with the foundations it needs
    mathematics = next(s["concept"] for s in session_manager.get(sid).report["math_plan"])
    record(sid, mathematics, False)
    record(sid, next(s["concept"] for s in session_manager.get(sid).report["learning_plan"]), False)
    before = plan(sid)
    offered = {a["concept"]: a for a in before["adjustments"] if a["can_override"]}
    assert {"Neural Networks", "Linear Algebra", mathematics} < set(offered)
    for concept, shown in offered.items():
        assert override(sid, concept, "reject").status_code == 200, concept
        session_manager.sessions.clear()  # a reload: the choice was saved
        rejected = change(sid, concept)
        assert rejected["overridden"] and rejected["can_override"] and rejected["adjusted_hours"] == shown["original_hours"], concept
        assert override(sid, concept, "restore").status_code == 200, concept
        assert plan(sid)["hours_after"] == before["hours_after"] and change(sid, concept) == shown, concept


def test_a_rejected_subject_takes_no_time_on_the_calendar_until_it_is_restored(sid):
    def scheduled():
        body = client.get(f"/api/session/{sid}/calendar", params={"today": "2026-12-22"}).json()
        return {item["concept"] for day in body["days"] for item in day["items"]}

    record(sid, "Linear Algebra", False)
    assert "Linear Algebra" in scheduled()
    override(sid, "Linear Algebra", "reject")
    assert "Linear Algebra" not in scheduled()
    override(sid, "Linear Algebra", "restore")
    assert "Linear Algebra" in scheduled()


def test_a_choice_can_be_undone_after_the_plan_stopped_offering_it(sid):
    record(sid, "Neural Networks", False)
    assert override(sid, "Linear Algebra", "reject").status_code == 200  # a root cause of the failure ...
    assert override(sid, "Neural Networks", "reject").status_code == 200  # ... which is no longer listed once the failure itself is rejected
    assert change(sid, "Linear Algebra") is None
    done = override(sid, "Linear Algebra", "restore")
    assert done.status_code == 200 and done.json()["overrides"] == {"Neural Networks": "reject"}


@pytest.mark.parametrize("concept", ["Nope", "", "Linear Algebra", "Quantum Computing", "Math: Nothing"])
def test_a_concept_with_nothing_to_change_is_refused_and_nothing_is_saved(sid, concept):
    for action in ("reject", "restore"):  # Linear Algebra is called known and nothing speaks against it yet
        assert override(sid, concept, action).status_code == 404
    assert "adaptive_overrides" not in session_manager.get(sid).report
