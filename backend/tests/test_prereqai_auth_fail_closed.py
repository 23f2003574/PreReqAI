"""Authentication must not fail open: a required token that is missing or blank closes the API (503), and the local default is unchanged."""
import pytest
from starlette.testclient import TestClient

from backend import api_auth
from backend.main import app

pytestmark = pytest.mark.prereqai


@pytest.fixture
def client(monkeypatch, tmp_path):
    for name in (api_auth.TOKEN_ENV, api_auth.NEXT_TOKEN_ENV, api_auth.REQUIRE_ENV):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(api_auth.DIR_ENV, str(tmp_path / "auth"))
    monkeypatch.setenv("PREREQAI_ALLOW_TESTSERVER", "1")
    return TestClient(app)


def test_the_local_default_is_open_and_reported_disabled(client):
    assert client.get("/api/session").status_code == 200
    assert client.get("/health").json()["auth"] == "disabled"


def test_required_authentication_without_a_token_closes_the_api(client, monkeypatch):
    monkeypatch.setenv(api_auth.REQUIRE_ENV, "1")
    response = client.get("/api/session")
    assert response.status_code == 503 and response.json()["stage"] == "authentication"
    assert client.post("/api/prerequisites/analyze").status_code == 503
    assert api_auth.auth_state() == "misconfigured" and client.get("/health").status_code == 200 and "auth" not in client.get("/health").json()  # the probe stays reachable and says nothing about the setting


@pytest.mark.parametrize("blank", ["   ", "\t", " \n "])
def test_a_whitespace_token_is_a_configuration_error_not_no_token(client, monkeypatch, blank):
    monkeypatch.setenv(api_auth.TOKEN_ENV, blank)
    assert client.get("/api/session").status_code == 503
    assert api_auth.auth_state() == "misconfigured" and "auth" not in client.get("/health").json()


def test_an_empty_token_variable_still_means_unset(client, monkeypatch):
    monkeypatch.setenv(api_auth.TOKEN_ENV, "")
    assert client.get("/api/session").status_code == 200


def test_a_valid_token_is_enforced_and_reported_enabled(client, monkeypatch):
    monkeypatch.setenv(api_auth.TOKEN_ENV, "s3cret")
    monkeypatch.setenv(api_auth.REQUIRE_ENV, "1")
    assert client.get("/api/session").status_code == 401
    assert client.get("/api/session", headers={"Authorization": "Bearer s3cret"}).status_code == 200
    assert "auth" not in client.get("/health").json()  # anonymous
    assert client.get("/health", headers={"Authorization": "Bearer s3cret"}).json()["auth"] == "enabled"


def test_the_next_token_alone_satisfies_required_authentication(client, monkeypatch):
    monkeypatch.setenv(api_auth.NEXT_TOKEN_ENV, "n3xt")
    monkeypatch.setenv(api_auth.REQUIRE_ENV, "true")
    assert client.get("/api/session", headers={"Authorization": "Bearer n3xt"}).status_code == 200


@pytest.mark.parametrize("host,warns", [("127.0.0.1", False), ("::1", False), ("localhost", False), ("0.0.0.0", True), ("192.168.1.5", True)])
def test_the_socket_a_request_arrived_on_is_checked_for_exposure(monkeypatch, caplog, host, warns):
    monkeypatch.delenv(api_auth.TOKEN_ENV, raising=False)
    monkeypatch.setattr(api_auth, "_warned_sockets", set())
    with caplog.at_level("WARNING", logger="prereqai.security"):
        api_auth._warn_exposed_socket({"server": (host, 8000)})
        api_auth._warn_exposed_socket({"server": (host, 8000)})  # once per address
    assert caplog.text.count("without PREREQAI_API_TOKEN") == (1 if warns else 0)


def test_a_token_removes_the_exposure_warning(monkeypatch, caplog, client):
    monkeypatch.setenv(api_auth.TOKEN_ENV, "t")
    monkeypatch.setattr(api_auth, "_warned_sockets", set())
    with caplog.at_level("WARNING", logger="prereqai.security"):
        client.get("/api/session", headers={"Authorization": "Bearer t"})
    assert "without PREREQAI_API_TOKEN" not in caplog.text
