"""The API contract: typed success bodies, the shared failure envelope and a committed OpenAPI snapshot."""
import pytest
from fastapi.testclient import TestClient

from backend.api import schemas
from backend.api.workflow_result import FailureEnvelope
from backend.main import app
from backend.openapi_contract import SNAPSHOT, render

pytestmark = pytest.mark.prereqai
METHODS = ("get", "post", "put", "patch", "delete")


def _operations():
    spec = app.openapi()
    return spec, [(m, p, op) for p, item in spec["paths"].items() for m, op in item.items() if m in METHODS and not p.startswith("/api/tasks")]  # the optional recovery-decision API is a separate subsystem


def test_the_committed_snapshot_matches_the_live_document_and_is_deterministic():
    assert render() == render() and SNAPSHOT.read_text(encoding="utf-8") == render(), "the API changed: run python -m backend.openapi_contract and commit the snapshot"


def test_at_least_ninety_percent_of_operations_have_a_structured_success_schema():
    spec, ops = _operations()
    structured = 0
    for method, path, op in ops:
        schema = op["responses"].get("200", {}).get("content", {}).get("application/json", {}).get("schema", {})
        if "$ref" in schema:
            body = spec["components"]["schemas"][schema["$ref"].rsplit("/", 1)[1]]
            assert body.get("properties", {}).get("status"), (method, path)
            structured += 1
    file_responses = [(m, p) for m, p, op in ops if "application/json" not in op["responses"].get("200", {}).get("content", {})]
    assert len(ops) >= 54 and structured / len(ops) >= 0.9 and structured == len(ops) - len(file_responses), file_responses
    assert set(file_responses) == {("get", "/api/session/{session_id}/plan"), ("get", "/api/session/{session_id}/calendar.ics")}


def test_every_modelled_route_exists_and_every_json_route_is_modelled():
    _, ops = _operations()
    existing = {(m, p) for m, p, _ in ops}
    assert set(schemas.SUCCESS_MODELS) <= existing
    assert existing - set(schemas.SUCCESS_MODELS) == {("get", "/api/session/{session_id}/plan"), ("get", "/api/session/{session_id}/calendar.ics")}


def test_errors_use_the_shared_failure_envelope_in_the_document():
    spec, ops = _operations()
    for method, path, op in ops:
        for code, response in op["responses"].items():
            if code in ("404", "422", "400", "409", "413", "504"):
                assert response["content"]["application/json"]["schema"]["$ref"].endswith("/FailureEnvelope"), (method, path, code)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    for name, folder in (("PREREQAI_SESSION_DIR", "s"), ("PREREQAI_PROFILE_DIR", "p"), ("PREREQAI_ANALYSIS_CACHE_DIR", "c"), ("PREREQAI_JOBS_DIR", "j"), ("PREREQAI_AUTH_DIR", "a"), ("PREREQAI_SLOTS_DIR", "sl")):
        monkeypatch.setenv(name, str(tmp_path / folder))
    monkeypatch.setenv("PREREQAI_CUSTOM_CONCEPTS", str(tmp_path / "custom.json"))
    for name in ("PREREQAI_API_TOKEN", "PREREQAI_API_TOKEN_NEXT", "PREREQAI_API_TOKENS", "PREREQAI_REQUIRE_AUTH", "PREREQAI_TOKEN_REGISTRY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PREREQAI_TOKEN_REGISTRY", str(tmp_path / "none.json"))
    return TestClient(app)


@pytest.mark.parametrize("method, path, model, query", [
    ("get", "/api/me/export", schemas.MyExport, ""),
    ("get", "/api/session", schemas.SessionList, ""),
    ("get", "/api/profiles", schemas.Profiles, ""),
    ("get", "/api/custom-concepts", schemas.CustomConcepts, ""),
    ("get", "/health", schemas.Health, ""),
    ("get", "/ready", schemas.Ready, ""),
    ("delete", "/api/me/data", schemas.MyErased, "?confirm=true"),
])
def test_real_responses_validate_against_their_documented_models(client, method, path, model, query):
    response = getattr(client, method)(path + query)
    assert response.status_code == 200, response.text
    parsed = model.model_validate(response.json())
    assert response.json()["status"] in ("success", "ok", "ready") and parsed is not None


def test_a_profile_and_a_review_queue_validate_and_a_missing_session_is_the_failure_envelope(client):
    created = client.patch("/api/profiles/ada", json={"add_known": ["Probability"]})
    assert created.status_code == 200, created.text
    profile = schemas.Profile.model_validate(created.json())
    assert profile.name == "ada" and "Probability" in (profile.known or [])
    assert schemas.Profiles.model_validate(client.get("/api/profiles").json()).profiles[0]["name"] == "ada"
    queue = client.get("/api/review?profile=ada")
    assert queue.status_code == 200 and schemas.Review.model_validate(queue.json()).profile == "ada"
    missing = client.get("/api/session/no-such-session")
    assert missing.status_code == 404 and FailureEnvelope.model_validate(missing.json()).status == "failure"
    invalid = client.post("/api/review/grade", json={})
    assert invalid.status_code == 422 and FailureEnvelope.model_validate(invalid.json()).stage == "input"
    gone = client.delete("/api/profiles/ada?confirm=true")
    assert gone.status_code == 200 and schemas.ProfileDeleted.model_validate(gone.json()).deleted is True


def test_the_envelope_allows_extra_keys_so_a_response_can_grow():
    body = schemas.SuccessEnvelope.model_validate({"status": "success", "feature": "x", "stage": "y", "warnings": [], "new_key": 1})
    assert body.model_dump()["new_key"] == 1
    with pytest.raises(Exception):
        schemas.SuccessEnvelope.model_validate({"status": "failure"})
