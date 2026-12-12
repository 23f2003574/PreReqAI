"""The trajectory, consent and attempt-log responses have typed contracts: real responses validate field by field, and a producer that drifts becomes a 500 instead of a silently wrong body.

Before these models the three were loose (`concepts: list[dict]`, consent `state: str` with no rule tying `valid` to it, attempt-log `events: list[dict]` with every field optional), so the drifted
bodies below were accepted as they were."""
import json

import pytest

from backend import learner_consent, learner_profile
from backend.api import response_validation, schemas
from backend.prereqai_eval import predictive
from backend.tests.test_prereqai_attempt_log_export import A, export, seed, server  # noqa: F401  (the authenticated two-learner server fixture)

pytestmark = pytest.mark.prereqai
STATEMENT = "I agree that my pseudonymised quiz attempts may be exported for research."


@pytest.fixture(autouse=True)
def validating(monkeypatch):
    monkeypatch.setenv(response_validation.ENV, "1")


def ok(response):
    assert response.status_code == 200 and response.json().get("stage") != "response_validation", response.text[:400]
    return response.json()


def drifted(response, *locations):
    assert response.status_code == 500, response.text[:400]
    body = response.json()
    assert body["stage"] == "response_validation"
    found = {item["location"] for item in json.loads(body["error"]["message"])}
    assert set(locations) <= found, found
    return found


def test_a_real_trajectory_validates_point_by_point(server):
    seed(server, A)
    body = ok(server.get("/api/profiles/me/trajectory", headers=A))
    parsed = schemas.Trajectory.model_validate(body)
    assert parsed.concepts and all(isinstance(c, schemas.TrajectoryConcept) for c in parsed.concepts)
    points = [p for c in parsed.concepts for p in c.points]
    assert points and all(0 <= p.low <= p.p <= p.high <= 1 and p.answers >= 1 for p in points)
    assert {c.history for c in parsed.concepts} <= {"none", "sparse", "ok"}


def test_consent_validates_in_every_state_the_learner_can_reach(server):
    seed(server, A)
    states = [ok(server.get("/api/profiles/me/consent", headers=A))["state"]]
    states.append(ok(server.put("/api/profiles/me/consent", json={"statement": STATEMENT, "expires_days": 30}, headers=A))["state"])
    states.append(ok(server.delete("/api/profiles/me/consent", headers=A))["state"])
    assert states == ["none", "granted", "revoked"]


def test_a_real_attempt_log_validates_event_by_event(server):
    seed(server, A)
    document = ok(export(server, A))
    parsed = schemas.AttemptLogExport.model_validate(document)
    assert len(parsed.events) == 3 and all(isinstance(e, schemas.AttemptLogEvent) for e in parsed.events)
    assert {e.answer_format for e in parsed.events} == {"choice"} and parsed.provenance == "unknown"


def test_a_trajectory_estimate_outside_zero_to_one_is_a_500(server, monkeypatch):
    seed(server, A)
    real = learner_profile.mastery_trajectory

    def broken(quiz):
        rows = real(quiz)
        rows[0]["points"][0]["p"] = 1.7
        rows[0]["history"] = "trend"
        return rows

    monkeypatch.setattr(learner_profile, "mastery_trajectory", broken)
    drifted(server.get("/api/profiles/me/trajectory", headers=A), "concepts.0.points.0.p", "concepts.0.history")


def test_consent_that_claims_validity_without_a_grant_is_a_500(server, monkeypatch):
    seed(server, A)
    monkeypatch.setattr(learner_consent, "status", lambda directory, learner, now=None: {"state": "revoked", "valid": True, "learner": learner})
    drifted(server.get("/api/profiles/me/consent", headers=A))
    monkeypatch.setattr(learner_consent, "status", lambda directory, learner, now=None: {"state": "withdrawn", "valid": False, "learner": learner})
    drifted(server.get("/api/profiles/me/consent", headers=A), "state")


def test_an_attempt_log_event_missing_its_question_is_a_500(server, monkeypatch):
    seed(server, A)
    real = predictive.export_documents

    def broken(*args, **kwargs):
        document = real(*args, **kwargs)
        del document["events"][0]["question_id"]
        document["events"][1]["confidence"] = "very"
        document["version"] = 2
        return document

    monkeypatch.setattr(predictive, "export_documents", broken)
    drifted(export(server, A), "events.0.question_id", "events.1.confidence", "version")


def test_the_models_reject_drift_directly():
    with pytest.raises(ValueError):
        schemas.LearnerConsent.model_validate({"state": "granted", "valid": False})
    with pytest.raises(ValueError):
        schemas.TrajectoryPoint.model_validate({"time": "2026-12-01T10:00:00Z", "answers": 0, "correct": True, "p": 0.5, "low": 0.4, "high": 0.6, "mastered": False})
    assert schemas.LearnerConsent.model_validate({"state": "granted", "valid": True}).valid
    assert schemas.LearnerConsent.__name__ == "LearnerConsentResponse"
    assert schemas.TrajectoryConcept.model_validate({"concept": "C", "answers": 0, "history": "none", "extra_key": 1}).points == []  # a record can still grow new keys
