"""A subject the learner marked studied comes back into the plan when assessed answers show it is not learnt, as a subject marked known does; calendar, progress and the adaptive plan agree,
and the studied mark itself is never changed (23 Dec 2026)."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from backend import adaptive_plan, learner_profile, spaced_review, study_calendar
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
    found = platform.analyze(MIXTRAL)["session_id"]
    assert client.post(f"/api/prerequisites/sessions/{found}/studied", params={"concept": "Attention"}).status_code == 200
    yield found
    session_manager.sessions.clear()


def record(sid, concept, correct, n=3, confidence="high"):
    session = session_manager.get(sid)
    for i in range(n):
        session.quiz_attempts.append({"graded": True, "concept": concept, "correct": correct, "outcome": "knew" if correct else "missed", "confidence": confidence, "question_id": f"{concept}:{i % 3 + 1}"})
    session_manager.save(session)


def calendar_concepts(sid):
    body = client.get(f"/api/session/{sid}/calendar").json()
    return {item["concept"] for day in body["days"] for item in day.get("items", [])}, body["studied"]


def progress(sid, concept):
    return next(item for item in client.get(f"/api/session/{sid}").json()["study_progress"] if item["concept"] == concept)


def test_studied_without_assessed_answers_stays_off_the_schedule(sid):
    concepts, studied = calendar_concepts(sid)
    assert "Attention" not in concepts and studied == ["Attention"] and progress(sid, "Attention")["completed"]


def test_confident_misses_bring_a_studied_subject_back(sid):
    record(sid, "Attention", False)
    body = client.get(f"/api/session/{sid}/adaptive-plan").json()
    change = next(a for a in body["adjustments"] if a["concept"] == "Attention")
    assert change["action"] == "reinstate" and change["adjusted_hours"] == 8 and change["can_override"] and "marked this studied" in change["reason"]
    assert "Attention" in [item["concept"] for item in body["plan"]] and body["remediation"]["Attention"]
    concepts, studied = calendar_concepts(sid)
    assert "Attention" in concepts and "Attention" not in studied
    assert progress(sid, "Attention")["completed"] is False and progress(sid, "Attention")["reinstated"]


def test_the_studied_mark_itself_is_unchanged(sid):
    record(sid, "Attention", False)
    client.get(f"/api/session/{sid}/adaptive-plan")
    assert any(item["concept"] == "Attention" and item["completed"] for item in session_manager.get(sid).report["study_progress"])


def test_rejecting_the_reinstatement_restores_the_studied_state(sid):
    record(sid, "Attention", False)
    assert client.post(f"/api/session/{sid}/adaptive-plan/override", json={"concept": "Attention", "action": "reject"}).status_code == 200
    concepts, studied = calendar_concepts(sid)
    assert "Attention" not in concepts and studied == ["Attention"] and progress(sid, "Attention")["completed"]


def test_correct_or_thin_evidence_does_not_bring_it_back(sid):
    record(sid, "Attention", True)
    record(sid, "Attention", False, n=1, confidence="low")
    assert "Attention" not in calendar_concepts(sid)[0]


def test_reinstated_studied_subject_goes_before_what_needs_it(sid):
    record(sid, "Attention", False)
    order = [item["concept"] for item in client.get(f"/api/session/{sid}/adaptive-plan").json()["plan"]]
    assert order.index("Attention") < order.index("Transformer")


def test_profile_failures_after_add_studied_reinstate_in_a_new_paper(tmp_path, monkeypatch):
    monkeypatch.setenv(learner_profile.PROFILE_DIR_ENV, str(tmp_path))
    path = tmp_path / "kim.json"
    learner_profile.save(path, [], ["Attention"], {})
    now = spaced_review.now()
    for days in (5, 2):
        for number in (1, 2, 3):
            learner_profile.record_quiz(path, f"Attention:{number}", "Attention", "missed", now - timedelta(days=days), {"correct": False, "confidence": "high", "seconds": 25})
    report = {"learning_plan": [{"concept": "Attention", "estimated_hours": 8}, {"concept": "Transformer", "estimated_hours": 10}], "math_plan": [],
              "study_progress": [{"concept": "Attention", "completed": True, "progress_percent": 100}, {"concept": "Transformer", "completed": False, "progress_percent": 0}], "missing_prerequisites": []}
    quiz = learner_profile.load_full(path)[0]["quiz"]
    adapted = adaptive_plan.adapted_report(report, [], None, quiz)
    steps, _, studied = study_calendar.plan_inputs(adapted)
    assert [s.concept for s in steps] == ["Attention", "Transformer"] and studied == [] and report["study_progress"][0]["completed"]
