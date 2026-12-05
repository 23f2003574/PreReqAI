"""Managed learner tokens: hashed at rest, expiring, revocable without a restart, shared by several processes."""
import json
import os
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
    if os.name != "nt":  # Windows has no group/other permission bits to check; the private directory is checked by its own tests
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

    errors = []

    def make(name):
        try:
            token_registry.create(name)
        except BaseException as error:  # a thread's exception would otherwise vanish and only show as a missing record
            errors.append(f"{name}: {type(error).__name__}: {error}")

    threads = [threading.Thread(target=make, args=(f"n{i}",)) for i in range(8)]
    [t.start() for t in threads], [t.join() for t in threads]
    assert errors == [] and len(token_registry.listing()) == 8


def _legacy_record(identifier="aaaabbbbcccc", name="ada", secret="s3cret-value"):
    """A registry record as the PBKDF2 version wrote it (no `v`)."""
    salt = "11" * 16
    token = f"prt_{identifier}.{secret}"
    record = {"id": identifier, "name": name, "salt": salt, "hash": token_registry._digest(token, salt, 1), "created": 1.0, "expires": None, "last_used": None, "revoked": None}
    return token, record


def test_new_records_use_the_keyed_digest_and_verify_quickly(registry):
    import hashlib

    token, _ = token_registry.create("ada")
    assert token_registry._load()[0]["v"] == token_registry.VERSION == 2
    token_registry.verify(token)
    slow = []
    original = hashlib.pbkdf2_hmac
    hashlib.pbkdf2_hmac = lambda *a, **k: slow.append(1) or original(*a, **k)  # operation count, not wall-clock time
    try:
        for _ in range(50):
            assert token_registry.verify(token) == "ada"
    finally:
        hashlib.pbkdf2_hmac = original
    assert slow == []  # a current record never runs the slow legacy hash


def test_a_legacy_pbkdf2_record_still_verifies_and_is_upgraded_once(registry, tmp_path):
    token, record = _legacy_record()
    token_registry._save([record])
    assert token_registry.verify(token + "x") is None and "v" not in token_registry._load()[0]  # a failed check upgrades nothing
    assert token_registry.verify(token) == "ada"
    upgraded = token_registry._load()[0]
    assert upgraded["v"] == 2 and upgraded["salt"] != record["salt"] and upgraded["hash"] != record["hash"]
    assert token_registry.verify(token) == "ada" and token_registry.verify(token + "x") is None
    assert token not in (tmp_path / "reg" / "tokens.json").read_text()


def test_revocation_applies_to_the_very_next_call_despite_the_cache(registry):
    token, identifier = token_registry.create("ada")
    assert token_registry.verify(token) == "ada"
    token_registry.revoke(identifier)
    assert token_registry.verify(token) is None and token_registry.listing()[0]["status"] == "revoked"


def test_a_registry_replaced_by_another_writer_is_seen_even_with_the_same_size(registry, tmp_path):
    token, identifier = token_registry.create("ada")
    target = tmp_path / "reg" / "tokens.json"
    assert token_registry.verify(token) == "ada"
    text = target.read_text()
    replacement = target.with_name("other.json")
    replacement.write_text(text.replace('"revoked": null', '"revoked": 1  '))  # same length, different content, new inode and time
    import os
    os.replace(replacement, target)
    assert token_registry.verify(token) is None


def test_an_unknown_id_does_the_same_work_as_a_known_one_and_nothing_secret_is_logged(registry, caplog, monkeypatch):
    token, identifier = token_registry.create("ada")
    calls = []
    real = token_registry._digest
    monkeypatch.setattr(token_registry, "_digest", lambda *a, **k: calls.append(a[0]) or real(*a, **k))
    with caplog.at_level("DEBUG"):
        assert token_registry.verify("prt_000000000000.guess") is None and token_registry.verify(token) == "ada"
    assert len(calls) == 2 and "guess" not in caplog.text and token not in caplog.text
    assert all(r["hash"] not in caplog.text for r in token_registry._load())


def test_a_legacy_upgrade_racing_with_creates_loses_no_record(registry):
    import threading

    token, record = _legacy_record()
    token_registry._save([record])
    threads = [threading.Thread(target=token_registry.verify, args=(token,))] + [threading.Thread(target=token_registry.create, args=(f"n{i}",)) for i in range(5)]
    [t.start() for t in threads], [t.join() for t in threads]
    names = sorted(r["name"] for r in token_registry._load())
    assert names == sorted(["ada", *[f"n{i}" for i in range(5)]]) and token_registry.verify(token) == "ada"


def _count_pbkdf2(monkeypatch):
    import hashlib

    calls = []
    real = hashlib.pbkdf2_hmac
    monkeypatch.setattr(hashlib, "pbkdf2_hmac", lambda *a, **k: calls.append(1) or real(*a, **k))
    return calls


def test_unknown_ids_run_the_legacy_workload_while_a_legacy_record_remains_and_not_after(registry, monkeypatch):
    token, record = _legacy_record()
    token_registry._save([record])
    calls = _count_pbkdf2(monkeypatch)
    assert token_registry.verify("prt_ffffffffffff.guess") is None
    unknown = len(calls)
    calls.clear()
    assert token_registry.verify(token + "x") is None  # a legacy id with a wrong secret: no upgrade, one legacy hash
    assert unknown == len(calls) == 1  # unknown and legacy ids do the same slow work
    assert token_registry.verify(token) == "ada"  # upgrades the record
    calls.clear()
    assert token_registry.verify("prt_ffffffffffff.guess") is None
    assert calls == []  # no legacy record left: no dummy legacy work


def test_forced_inode_reuse_and_unchanged_timestamp_cannot_keep_a_revoked_token_alive(registry, tmp_path):
    import os

    token, identifier = token_registry.create("ada")
    target = tmp_path / "reg" / "tokens.json"
    assert token_registry.verify(token) == "ada"  # cached
    before = target.stat()
    revoked = target.read_text().replace('"revoked": null', '"revoked": 1   ')
    assert len(revoked) == len(target.read_text())  # same size
    with open(target, "r+", encoding="utf-8") as handle:  # same inode: rewritten in place
        handle.write(revoked)
    os.utime(target, ns=(before.st_atime_ns, before.st_mtime_ns))  # same timestamp
    after = target.stat()
    assert (after.st_ino, after.st_size, after.st_mtime_ns) == (before.st_ino, before.st_size, before.st_mtime_ns)
    assert token_registry.verify(token) is None


def test_the_cache_skips_parsing_unchanged_bytes_and_has_no_platform_switch(registry, monkeypatch):
    import inspect

    assert "os.name" not in inspect.getsource(token_registry._load)  # the cache is no longer switched off on Windows: identity is the content, not inode or time
    token, _ = token_registry.create("ada")
    token_registry.verify(token)  # records the first use (a write) ...
    token_registry.verify(token)  # ... and caches the file as it is now
    parses = []
    real = token_registry.json.loads
    monkeypatch.setattr(token_registry.json, "loads", lambda *a, **k: parses.append(1) or real(*a, **k))
    for _ in range(5):
        assert token_registry.verify(token) == "ada"
    assert parses == []


def test_concurrent_create_rotate_and_revoke_keep_every_decision(registry):
    import threading

    tokens = [token_registry.create(f"n{i}") for i in range(6)]
    actions = [threading.Thread(target=token_registry.revoke, args=(tokens[i][1],)) for i in range(3)] + [threading.Thread(target=token_registry.rotate, args=(tokens[i][1],)) for i in range(3, 5)] + [threading.Thread(target=token_registry.create, args=("late",))]
    [t.start() for t in actions], [t.join() for t in actions]
    status = {r["id"]: r["status"] for r in token_registry.listing()}
    assert [status[tokens[i][1]] for i in range(5)] == ["revoked"] * 5 and status[tokens[5][1]] == "active"
    assert all(token_registry.verify(tokens[i][0]) is None for i in range(5)) and token_registry.verify(tokens[5][0]) == "n5"
    assert sum(1 for s in status.values() if s == "active") == 1 + 2 + 1  # n5, the two rotations' new tokens and "late"


def test_no_token_material_reaches_logs_when_verification_fails_or_the_registry_is_replaced(registry, caplog, tmp_path):
    token, _ = token_registry.create("ada")
    with caplog.at_level("DEBUG"):
        token_registry.verify(token + "x")
        (tmp_path / "reg" / "tokens.json").write_text("{not json")
        assert token_registry.verify(token) is None
    assert token not in caplog.text and token.split(".")[1] not in caplog.text
