"""PREREQAI_VALIDATE_RESPONSES=1 checks real responses against their models; a mismatch is a 500 that names fields and error kinds and never a value."""
import json
import typing

import pytest
from fastapi.testclient import TestClient

from backend.api import response_validation, schemas
from backend.main import app

pytestmark = pytest.mark.prereqai
SAMPLE = "examples/prerequisites/sample-paper.pdf"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    for name, folder in (("PREREQAI_SESSION_DIR", "s"), ("PREREQAI_PROFILE_DIR", "p"), ("PREREQAI_ANALYSIS_CACHE_DIR", "c"), ("PREREQAI_JOBS_DIR", "j"), ("PREREQAI_AUTH_DIR", "a"), ("PREREQAI_SLOTS_DIR", "sl"),
                         ("PREREQAI_RATE_DIR", "r"), ("PREREQAI_METRICS_DIR", "m")):
        monkeypatch.setenv(name, str(tmp_path / folder))
    monkeypatch.setenv("PREREQAI_CUSTOM_CONCEPTS", str(tmp_path / "custom.json"))
    for name in ("PREREQAI_API_TOKEN", "PREREQAI_API_TOKEN_NEXT", "PREREQAI_API_TOKENS", "PREREQAI_REQUIRE_AUTH"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PREREQAI_TOKEN_REGISTRY", str(tmp_path / "none.json"))
    monkeypatch.setenv(response_validation.ENV, "1")
    return TestClient(app, base_url="http://localhost")


def test_a_whole_learner_journey_validates_against_the_models(client):
    with open(SAMPLE, "rb") as handle:
        analysed = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")})
    assert analysed.status_code == 200, analysed.text
    sid = analysed.json()["session_id"]
    client.patch("/api/profiles/ada", json={"add_known": ["Probability"]})
    paths = [("get", "/api/session"), ("get", f"/api/session/{sid}"), ("get", f"/api/session/{sid}/reading-list"), ("get", f"/api/session/{sid}/evidence"), ("get", f"/api/session/{sid}/quiz/progress"),
             ("get", f"/api/session/{sid}/adaptive-plan"), ("get", f"/api/session/{sid}/adaptive-plan/assessment"), ("get", f"/api/session/{sid}/diagnostic/question"), ("get", f"/api/session/{sid}/paper-quiz"),
             ("get", f"/api/session/{sid}/quiz/question"), ("get", f"/api/session/{sid}/calendar"), ("get", "/api/profiles"), ("get", "/api/profiles/ada"), ("get", "/api/profiles/ada/export"),
             ("get", "/api/review?profile=ada"), ("get", "/api/review/schedule?profile=ada"), ("get", "/api/custom-concepts"), ("get", "/api/me/export"), ("get", "/health"), ("get", "/ready")]
    for method, path in paths:
        response = getattr(client, method)(path)
        assert response.status_code == 200 and response.json().get("stage") != "response_validation", (path, response.text[:300])
    view = schemas.SessionView.model_validate(client.get(f"/api/session/{sid}").json())
    assert view.readiness is not None and view.study_progress and isinstance(view.study_progress[0], schemas.StudyProgressItem)
    known = client.post(f"/api/prerequisites/sessions/{sid}/studied", params={"concept": view.study_progress[0].concept})
    assert known.status_code == 200 and known.json().get("stage") != "response_validation", known.text[:300]


def test_a_mismatching_body_becomes_a_500_that_names_the_field_and_never_the_value(client, monkeypatch):
    secret = "ada-private-learner-value"
    client.patch("/api/profiles/ada", json={"add_known": ["Probability"]})
    monkeypatch.setitem(schemas.SUCCESS_MODELS, ("get", "/api/profiles"), type("Strict", (schemas.SuccessEnvelope,), {"__annotations__": {"profiles": list[int]}}))
    response = client.get("/api/profiles")
    assert response.status_code == 500
    body = response.json()
    assert body["status"] == "failure" and body["stage"] == "response_validation" and "GET /api/profiles" in body["detail"]
    found = json.loads(body["error"]["message"])
    assert {"location": "profiles.0", "type": "int_type"} in found and "ada" not in response.text
    assert secret not in response.text


def test_validation_is_off_by_default_and_leaves_bodies_untouched(client, monkeypatch):
    monkeypatch.delenv(response_validation.ENV)
    monkeypatch.setitem(schemas.SUCCESS_MODELS, ("get", "/api/profiles"), type("Strict", (schemas.SuccessEnvelope,), {"__annotations__": {"profiles": list[int]}}))
    assert client.get("/api/profiles").status_code == 200


def test_the_covered_learner_models_no_longer_use_untyped_dict_lists():
    def walk(annotation):
        origin = typing.get_origin(annotation)
        args = typing.get_args(annotation)
        if origin is list and args and (args[0] is dict or typing.get_origin(args[0]) is dict):
            yield annotation
        for arg in args:
            yield from walk(arg)

    covered = (schemas.SessionList, schemas.SessionView, schemas.Progress, schemas.Profiles, schemas.Profile, schemas.Review, schemas.ReadingList, schemas.Evidence)
    for model in covered:
        for field in model.model_fields.values():
            assert list(walk(field.annotation)) == [], (model.__name__, field.annotation)
    assert schemas.SessionList.model_fields["sessions"].annotation == list[schemas.SessionSummary]


def test_check_reports_locations_and_kinds_only():
    found = response_validation.check(schemas.Profiles, json.dumps({"status": "success", "profiles": [{"name": "x", "readable": "SECRET"}]}).encode())
    assert found == [{"location": "profiles.0.readable", "type": "bool_parsing"}] and "SECRET" not in json.dumps(found)
    assert response_validation.check(schemas.Profiles, b"not json") == [{"location": "", "type": "not_json"}]
    assert response_validation.check(schemas.Profiles, b'{"status": "success", "profiles": []}') is None
