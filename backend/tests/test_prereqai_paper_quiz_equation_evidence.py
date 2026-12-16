"""Equation items ("which subject do you need to read this equation") test recognition of notation, not knowledge of the subject: their answers are checked and quoted but change no
mastery estimate, adaptive-plan adjustment or learner-profile row (16 Dec audit task 4)."""
import json

import pytest
from fastapi.testclient import TestClient

from backend import adaptive_plan
from backend.main import app
from backend.session import session_manager
from backend.tutor import paper_quiz, quiz_session

pytestmark = pytest.mark.prereqai
PDFS = {n: f"backend/prereqai_eval/benchmark/pdfs/{n}.pdf" for n in ("dpo", "mixtral")}
client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)


@pytest.fixture(scope="module")
def setup(tmp_path_factory):
    profiles = tmp_path_factory.mktemp("profiles")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
        patch.setenv("PREREQAI_PROFILE_DIR", str(profiles))
        sessions = {}
        for name, path in PDFS.items():
            with open(path, "rb") as handle:
                body = client.post("/api/prerequisites/analyze", files={"paper": (f"{name}.pdf", handle, "application/pdf")}, data={"profile": f"learner-{name}"}).json()
            sessions[name] = body["session_id"]
        yield sessions, profiles


def _profile(profiles, name):
    files = sorted(profiles.rglob("*.json"))
    return [json.loads(f.read_text()) for f in files if name in f.name]


def test_answering_every_equation_item_changes_no_mastery_plan_or_profile(setup):
    sessions, profiles = setup
    for name, sid in sessions.items():
        session = session_manager.get(sid)
        equations = [q for q in paper_quiz.build_comprehension(session) if q["kind"] == "equation"]
        assert equations, name
        assert all("(it uses" not in q["prompt"] for q in equations), name
        before_plan = adaptive_plan.propose(session.report, session.quiz_attempts, {}, None, None)
        before_profile = _profile(profiles, name)
        for question in equations:
            body = client.post(f"/api/session/{sid}/paper-quiz/answer", json={"question_id": question["question_id"], "attempt": question["answer"], "confidence": "high"}).json()
            assert body["verdict"]["correct"] is True and body["verdict"]["evidence"] == "recognition" and body["verdict"]["cue"] == question["cue"], name
            assert body["verdict"]["quotation"] == question["quotation"] and body["verdict"]["page_number"] == question["page_number"]
            assert body["review"]["recorded"] is False and body["review"]["evidence"] == "recognition"
            assert not any(row["concept"] == question["concept"] for row in body["progress"]["concepts"]) and question["concept"] not in body["assessed"]
        session = session_manager.get(sid)
        assert adaptive_plan.evidence_from_attempts(session.quiz_attempts) == {}
        assert adaptive_plan.propose(session.report, session.quiz_attempts, {}, None, None) == before_plan
        assert _profile(profiles, name) == before_profile
        again = client.post(f"/api/session/{sid}/paper-quiz/answer", json={"question_id": equations[0]["question_id"], "attempt": "x", "confidence": "low"})
        assert again.status_code == 409 or again.json().get("status") != "success"


def test_claim_items_still_count_as_evidence(setup):
    sessions, profiles = setup
    sid = sessions["dpo"]
    claim = next(q for q in paper_quiz.build_comprehension(session_manager.get(sid)) if q["kind"] == "claim")
    body = client.post(f"/api/session/{sid}/paper-quiz/answer", json={"question_id": claim["question_id"], "attempt": claim["answer"], "confidence": "medium"}).json()
    assert body["verdict"]["evidence"] == "assessed" and body["review"]["saved"] is True
    assert claim["concept"] in adaptive_plan.evidence_from_attempts(session_manager.get(sid).quiz_attempts)


def test_a_self_reported_equation_outcome_is_not_progress():
    class Session:
        quiz_attempts = [{"question_id": "equation~1:1", "concept": "Calculus", "outcome": "knew", "revealed": True, "kind": "paper", "evidence": "recognition"}]
    assert quiz_session.progress(Session())["concepts"] == []
