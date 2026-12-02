"""An anonymous caller learns nothing about the server's configuration or failures: /health is minimal, and an unexpected 500 carries a generic message and a request id, never the exception."""
import pytest
from starlette.testclient import TestClient

from backend import api_auth, rate_limit
from backend.main import app

pytestmark = pytest.mark.prereqai
MINIMAL = {"status", "service", "version"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    for name in (api_auth.TOKEN_ENV, api_auth.NEXT_TOKEN_ENV, api_auth.REQUIRE_ENV, "PREREQAI_API_TOKENS", *rate_limit.CLASSES.values()):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(api_auth.DIR_ENV, str(tmp_path / "a"))
    monkeypatch.setenv("PREREQAI_SLOTS_DIR", str(tmp_path / "s"))
    return monkeypatch


def client():
    return TestClient(app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False)


def test_without_a_configured_token_local_use_still_sees_the_full_health(env):
    body = client().get("/health").json()
    assert MINIMAL <= set(body) and body["auth"] == "disabled" and "analysis" in body


def test_an_anonymous_or_wrong_token_caller_gets_only_the_minimal_health(env):
    env.setenv(api_auth.TOKEN_ENV, "health-token-1")
    env.setenv(rate_limit.CLASSES["analyze"], "abc")  # a misconfiguration that would be listed as a warning
    for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "Basic x"}):
        response = client().get("/health", headers=headers)
        assert response.status_code == 200 and set(response.json()) == MINIMAL and "PREREQAI" not in response.text


def test_a_valid_token_sees_the_detailed_health_including_warnings(env):
    env.setenv(api_auth.TOKEN_ENV, "health-token-1")
    env.setenv(rate_limit.CLASSES["analyze"], "abc")
    body = client().get("/health", headers={"Authorization": "Bearer health-token-1"}).json()
    assert body["auth"] == "enabled" and "analysis" in body and any("PREREQAI_RATE_ANALYZE" in w for w in body["warnings"])


def test_a_named_learners_token_is_an_operator_too_and_a_broken_configuration_shows_nothing(env):
    env.setenv("PREREQAI_API_TOKENS", "alice:alice-token-0001")
    assert client().get("/health", headers={"Authorization": "Bearer alice-token-0001"}).json()["auth"] == "enabled"
    env.setenv("PREREQAI_API_TOKENS", "broken")
    assert set(client().get("/health", headers={"Authorization": "Bearer broken"}).json()) == MINIMAL
    env.delenv("PREREQAI_API_TOKENS")
    env.setenv(api_auth.REQUIRE_ENV, "1")  # required but no token: misconfigured
    assert set(client().get("/health").json()) == MINIMAL


def test_an_unexpected_error_returns_a_generic_message_and_a_request_id_and_logs_the_cause(env, caplog):
    import backend.session as session

    env.setattr(session.session_manager, "get", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom at /home/user/secret/path.py line 3")))
    with caplog.at_level("ERROR"):
        response = client().get("/api/session/00000000-0000-4000-8000-000000000000")
    assert response.status_code == 500
    text = response.text
    assert "boom" not in text and "/home/user" not in text and "RuntimeError" not in text
    body = response.json()
    assert body["status"] == "failure" and body["detail"] == "The request failed unexpectedly" and body["error"]["type"] is None
    request_id = response.headers.get("x-request-id")
    assert request_id and request_id in body["hint"]
    assert any("boom at /home/user/secret/path.py" in (r.exc_text or "") or "RuntimeError" in (r.exc_text or "") for r in caplog.records)  # the cause is in the server log


def test_a_handled_failure_still_names_its_own_error(env):
    body = client().post("/api/prerequisites/analyze", files={"paper": ("x.pdf", b"not a pdf", "application/pdf")}).json()
    assert body["status"] == "failure" and body["error"]["message"]  # an expected 400 keeps its useful message
