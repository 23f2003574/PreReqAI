import importlib

from fastapi.testclient import TestClient

import backend.main as main

PREFLIGHT = {"Origin": "https://app.example.com", "Access-Control-Request-Method": "POST"}


def _client(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("PREREQAI_CORS_ORIGINS", raising=False)
    else:
        monkeypatch.setenv("PREREQAI_CORS_ORIGINS", value)
    return TestClient(importlib.reload(main).app)


def test_cors_is_off_by_default_and_for_blank_values(monkeypatch):
    for value in (None, "", " , "):
        assert "access-control-allow-origin" not in _client(monkeypatch, value).options("/health", headers=PREFLIGHT).headers
    _client(monkeypatch, None)  # leave the module as a default import


def test_listed_origins_are_allowed_others_are_not(monkeypatch):
    client = _client(monkeypatch, "https://app.example.com/, https://other.example.com")
    assert client.options("/health", headers=PREFLIGHT).headers["access-control-allow-origin"] == "https://app.example.com"
    assert client.get("/health", headers={"Origin": "https://app.example.com"}).headers["access-control-allow-origin"] == "https://app.example.com"
    assert "access-control-allow-origin" not in client.get("/health", headers={"Origin": "https://evil.example"}).headers
    _client(monkeypatch, None)


def _snapshot_operations():
    import json
    from pathlib import Path

    snapshot = json.loads((Path(__file__).resolve().parents[1] / "openapi_snapshot.json").read_text())
    return [(path, method.upper()) for path, item in snapshot["paths"].items() for method in item]


def _concrete(path):
    import re

    return re.sub(r"\{[^}]+\}", "x", path)


def test_every_documented_method_passes_a_configured_origin_preflight(monkeypatch):
    client = _client(monkeypatch, "https://app.example.com")
    operations = _snapshot_operations()
    assert ("/api/profiles/{name}/consent", "PUT") in operations  # the method a hand-written list once left out
    assert {method for _, method in operations} >= {"GET", "POST", "PUT", "PATCH", "DELETE"}
    refused = []
    for path, method in operations:
        response = client.options(_concrete(path), headers={"Origin": "https://app.example.com", "Access-Control-Request-Method": method})
        if response.status_code != 200 or response.headers.get("access-control-allow-origin") != "https://app.example.com" or method not in response.headers.get("access-control-allow-methods", ""):
            refused.append((method, path, response.status_code))
    assert refused == []
    _client(monkeypatch, None)


def test_the_consent_put_preflight_from_an_unlisted_origin_is_still_refused(monkeypatch):
    client = _client(monkeypatch, "https://app.example.com")
    headers = {"Origin": "https://evil.example", "Access-Control-Request-Method": "PUT"}
    response = client.options("/api/profiles/ada/consent", headers=headers)
    assert response.status_code == 400 and "access-control-allow-origin" not in response.headers
    for path, method in _snapshot_operations():
        assert "access-control-allow-origin" not in client.options(_concrete(path), headers={"Origin": "https://evil.example", "Access-Control-Request-Method": method}).headers
    _client(monkeypatch, None)


def test_allowed_methods_come_from_the_routes(monkeypatch):
    _client(monkeypatch, "https://app.example.com")
    methods = main.route_methods(main.app)
    assert methods == sorted({method for _, method in _snapshot_operations()})  # the schema documents exactly the methods the routes answer
    assert "HEAD" not in methods and "OPTIONS" not in methods
    assert "TRACE" not in methods and "CONNECT" not in methods  # nothing beyond the routes is opened up
    _client(monkeypatch, None)
