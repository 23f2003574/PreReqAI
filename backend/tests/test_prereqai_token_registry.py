"""Managed learner tokens: hashed at rest, expiring, revocable without a restart, shared by several processes."""
import json
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from backend import api_auth, token_registry
from backend.main import app

pytestmark = pytest.mark.prereqai


@pytest.fixture()
def registry(tmp_path, monkeypatch):
    monkeypatch.setenv(token_registry.REGISTRY_ENV, str(tmp_path / "reg" / "tokens.json"))
    monkeypatch.setenv(api_auth.DIR_ENV, str(tmp_path / "auth"))
    for name in (api_auth.TOKEN_ENV, api_auth.NEXT_TOKEN_ENV, api_auth.NAMED_ENV, api_auth.REQUIRE_ENV):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(token_registry, "ITERATIONS", 1000)
    clock = [1_000_000.0]
    monkeypatch.setattr(token_registry, "_clock", lambda: clock[0])
    return clock


def _get(token=None, path="/api/me/export"):
    return TestClient(app).get(path, headers={"Authorization": f"Bearer {token}"} if token else {})


def test_the_file_holds_no_token_and_a_token_works_once_created(registry, tmp_path):
    token, identifier = token_registry.create("ada")
    text = (tmp_path / "reg" / "tokens.json").read_text()
    secret = token.split(".")[1]
    assert secret not in text and token not in text and identifier in text and "salt" in text
    assert token_registry.verify(token) == "ada" and token_registry.verify(token + "x") is None and token_registry.verify("prt_" + identifier + ".nope") is None
    assert (tmp_path / "reg" / "tokens.json").stat().st_mode & 0o077 == 0
    assert token_registry.state() == "on" and api_auth.auth_state() == "enabled"


def test_two_tokens_with_the_same_secret_get_different_salted_hashes(registry):
    token_registry.create("a"), token_registry.create("a")
    records = token_registry._load()
    assert records[0]["salt"] != records[1]["salt"] and records[0]["hash"] != records[1]["hash"]


def test_expiry_follows_the_clock(registry):
    token, _ = token_registry.create("ada", expires_days=1)
    assert token_registry.verify(token) == "ada"
    registry[0] += 86400 - 1
    assert token_registry.verify(token) == "ada"
    registry[0] += 2
    assert token_registry.verify(token) is None and token_registry.listing()[0]["status"] == "expired"


def test_last_used_is_recorded_without_a_write_per_request(registry):
    token, _ = token_registry.create("ada")
    assert token_registry.listing()[0]["last_used"] is None
    token_registry.verify(token)
    first = token_registry.listing()[0]["last_used"]
    registry[0] += 5
    token_registry.verify(token)
    assert first == 1_000_000.0 and token_registry.listing()[0]["last_used"] == first
    registry[0] += 120
    token_registry.verify(token)
    assert token_registry.listing()[0]["last_used"] == registry[0]


def test_requests_use_the_learner_namespace_and_revocation_applies_to_the_next_request(registry):
    token, identifier = token_registry.create("ada")
    assert _get().status_code == 401 and _get("prt_bad.bad").status_code == 403
    assert _get(token).status_code == 200
    token_registry.revoke(identifier)
    assert _get(token).status_code == 403
    assert token_registry.listing()[0]["status"] == "revoked"


def test_rotate_replaces_the_token_for_the_same_learner(registry):
    old, identifier = token_registry.create("ada")
    new, new_id = token_registry.rotate(identifier)
    assert new != old and new_id != identifier and token_registry.verify(old) is None and token_registry.verify(new) == "ada"
    assert [r["status"] for r in token_registry.listing()] == ["revoked", "active"]


def test_legacy_environment_tokens_keep_working_beside_the_registry(registry, monkeypatch):
    monkeypatch.setenv(api_auth.TOKEN_ENV, "legacy-token-1")
    monkeypatch.setenv(api_auth.NAMED_ENV, "bob:named-token-1")
    managed, _ = token_registry.create("ada")
    assert _get("legacy-token-1").status_code == 200 and _get("named-token-1").status_code == 200 and _get(managed).status_code == 200 and _get("other-token").status_code == 403


def test_a_registry_with_only_revoked_tokens_still_requires_a_token_and_a_broken_one_fails_closed(registry, tmp_path):
    token, identifier = token_registry.create("ada")
    token_registry.revoke(identifier)
    assert _get().status_code == 401
    (tmp_path / "reg" / "tokens.json").write_text("{not json")
    assert token_registry.state() == "broken" and _get(token).status_code == 503 and api_auth.auth_state() == "misconfigured"


def test_secrets_stay_out_of_logs_health_metrics_and_errors(registry, caplog):
    token, identifier = token_registry.create("ada")
    secret = token.split(".")[1]
    with caplog.at_level("DEBUG"):
        _get(token), _get(token + "x")
        health, ready, metrics = _get(token, "/health"), _get(token, "/ready"), _get(token, "/metrics")
    everything = caplog.text + health.text + ready.text + metrics.text + json.dumps(token_registry.listing())
    assert secret not in everything and "hash" not in json.dumps(token_registry.listing())
    for bad in (lambda: token_registry.create("bad name"), lambda: token_registry.revoke("nope"), lambda: token_registry.create("a", expires_days=-1)):
        with pytest.raises(token_registry.RegistryError) as error:
            bad()
        assert secret not in str(error.value)


def test_a_revocation_in_another_process_applies_here_without_a_restart(registry, tmp_path):
    token, identifier = token_registry.create("ada")
    assert _get(token).status_code == 200
    env = {**__import__("os").environ, token_registry.REGISTRY_ENV: str(tmp_path / "reg" / "tokens.json")}
    done = subprocess.run([sys.executable, "-m", "backend.token_registry", "tokens", "revoke", identifier], env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0 and token not in done.stdout + done.stderr
    assert _get(token).status_code == 403


def test_the_command_creates_lists_and_rotates(registry, tmp_path):
    env = {**__import__("os").environ, token_registry.REGISTRY_ENV: str(tmp_path / "reg" / "tokens.json")}

    def run(*args):
        return subprocess.run([sys.executable, "-m", "backend.token_registry", "tokens", *args], env=env, capture_output=True, text=True, timeout=60)

    made = run("create", "ada", "--expires-days", "30")
    token = next(line.split(": ", 1)[1] for line in made.stdout.splitlines() if line.startswith("token: "))
    listed = run("list")
    assert made.returncode == 0 and token not in listed.stdout and json.loads(listed.stdout.splitlines()[0])["name"] == "ada"
    identifier = json.loads(listed.stdout.splitlines()[0])["id"]
    assert run("rotate", identifier).returncode == 0 and len(run("list").stdout.splitlines()) == 2
    assert run("revoke", "missing").returncode == 1


def test_concurrent_creates_do_not_lose_records(registry):
    import threading

    threads = [threading.Thread(target=token_registry.create, args=(f"n{i}",)) for i in range(8)]
    [t.start() for t in threads], [t.join() for t in threads]
    assert len(token_registry.listing()) == 8
