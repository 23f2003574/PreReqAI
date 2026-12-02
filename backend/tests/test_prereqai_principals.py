"""Per-principal data isolation: PREREQAI_API_TOKENS gives each learner a token of their own, and their profiles, sessions, jobs, cache entries and custom concepts are theirs alone (backend/principal.py)."""
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from backend import analysis_jobs, api_auth, principal
from backend.main import app

pytestmark = pytest.mark.prereqai
ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "examples" / "prerequisites" / "sample-paper.pdf"
ALICE, BOB = "alice-token-0001", "bobby-token-0002"
A, B = {"Authorization": f"Bearer {ALICE}"}, {"Authorization": f"Bearer {BOB}"}


@pytest.fixture
def server(tmp_path, monkeypatch):
    for name in ("PREREQAI_API_TOKEN", "PREREQAI_API_TOKEN_NEXT", "PREREQAI_REQUIRE_AUTH"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PREREQAI_API_TOKENS", f"alice:{ALICE},bob:{BOB}")
    for name, folder in (("PREREQAI_SESSION_DIR", "s"), ("PREREQAI_PROFILE_DIR", "p"), ("PREREQAI_ANALYSIS_CACHE_DIR", "c"), ("PREREQAI_JOBS_DIR", "j"), ("PREREQAI_AUTH_DIR", "a"), ("PREREQAI_SLOTS_DIR", "sl")):
        monkeypatch.setenv(name, str(tmp_path / folder))
    (tmp_path / "p").mkdir(mode=0o700)
    return TestClient(app, base_url="http://127.0.0.1:8000")


def analyse(client, headers):
    with open(SAMPLE, "rb") as handle:
        return client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}, headers=headers)


def test_a_token_resolves_to_a_stable_principal_and_no_token_text_is_in_the_id():
    one, two = principal.principal_id("alice"), principal.principal_id("bob")
    assert one != two and one == principal.principal_id("alice") and len(one) == 24
    assert "alice" not in one and principal.principal_id("a") != principal.principal_id("a\0")


def test_names_cannot_collide_through_ambiguous_parsing(monkeypatch):
    monkeypatch.setenv("PREREQAI_API_TOKENS", "ab:cdefgh12,a:b:cdefgh12")
    assert api_auth.named_tokens() == ([("ab", "cdefgh12"), ("a", "b:cdefgh12")], [])  # the name ends at the first colon, so "a" and "ab" are two principals with two tokens
    assert len({principal.principal_id(n) for n in ("a", "ab", "a\0", "a:b")}) == 4


@pytest.mark.parametrize("value", ["alice", "alice:short", "al ice:longenough1", "alice:longenough1,alice:otherlong22", "alice:longenough1,bob:longenough1", ":longenough1", "a/b:longenough1", ",,", "alice:has space token"])
def test_malformed_token_configuration_is_reported_and_serves_nothing(server, monkeypatch, value):
    monkeypatch.setenv("PREREQAI_API_TOKENS", value)
    found, problems = api_auth.named_tokens()
    assert problems or not found
    assert api_auth.auth_state() == "misconfigured" or not value.strip(",")
    if problems:
        response = server.get("/api/session", headers=A)
        assert response.status_code == 503 and ALICE not in response.text and "longenough1" not in response.text
        assert not any("longenough1" in problem or "otherlong22" in problem for problem in problems)


def test_a_legacy_token_repeated_as_a_named_token_is_rejected(monkeypatch):
    monkeypatch.setenv("PREREQAI_API_TOKEN", "legacy-token-123")
    monkeypatch.setenv("PREREQAI_API_TOKENS", "alice:legacy-token-123")
    assert api_auth.named_tokens()[1]


def test_profiles_are_private_to_their_principal(server):
    assert server.patch("/api/profiles/shared", json={"add_known": ["Calculus"]}, headers=A).status_code == 200
    assert server.get("/api/profiles/shared", headers=A).json()["known"] == ["Calculus"]
    assert server.get("/api/profiles/shared", headers=B).status_code == 404  # not "forbidden": its existence is not disclosed
    assert server.get("/api/profiles", headers=B).json()["profiles"] == []
    assert server.get("/api/profiles/shared/export", headers=B).status_code == 404
    assert server.delete("/api/profiles/shared?confirm=true", headers=B).status_code == 404
    assert server.get("/api/profiles/shared", headers=A).status_code == 200  # Bob's delete did nothing to Alice's
    assert server.delete("/api/profiles/shared?confirm=true", headers=A).status_code == 200
    server.patch("/api/profiles/shared", json={"add_known": ["Probability"]}, headers=B)  # Bob's own "shared" profile, not Alice's
    assert server.get("/api/profiles/shared", headers=B).json()["known"] == ["Probability"]


def test_sessions_are_private_to_their_principal(server):
    session = analyse(server, A).json()["session_id"]
    assert server.get(f"/api/session/{session}", headers=A).status_code == 200
    assert session in {s["session_id"] for s in server.get("/api/session", headers=A).json()["sessions"]}
    assert server.get(f"/api/session/{session}", headers=B).status_code == 404
    assert session not in json.dumps(server.get("/api/session", headers=B).json())
    assert server.delete(f"/api/session/{session}", headers=B).status_code == 404
    assert server.get(f"/api/session/{session}/plan", headers=B).status_code == 404
    assert server.get(f"/api/session/{session}", headers=A).status_code == 200
    assert server.delete(f"/api/session/{session}", headers=A).status_code == 200


def test_saved_sessions_stay_private_after_the_server_forgets_them_from_memory(server):
    from backend.session import session_manager

    session = analyse(server, A).json()["session_id"]
    session_manager.sessions.clear()  # as after a restart: only the files remain
    assert server.get(f"/api/session/{session}", headers=B).status_code == 404
    assert server.get(f"/api/session/{session}", headers=A).status_code == 200


def test_jobs_cannot_be_read_or_cancelled_by_another_principal(server):
    with open(SAMPLE, "rb") as handle:
        response = server.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}, headers={**A, "Prefer": "respond-async"})
    assert response.status_code == 202
    job = response.json()["job_id"]
    assert server.get(f"/api/prerequisites/jobs/{job}", headers=B).status_code == 404
    assert server.delete(f"/api/prerequisites/jobs/{job}", headers=B).status_code == 404
    deadline = time.time() + 60
    while time.time() < deadline and server.get(f"/api/prerequisites/jobs/{job}", headers=A).json()["status"] not in ("succeeded", "failed"):
        time.sleep(0.2)
    final = server.get(f"/api/prerequisites/jobs/{job}", headers=A).json()
    assert final["status"] == "succeeded"
    assert server.get(f"/api/session/{final['result']['session_id']}", headers=A).status_code == 200  # the job's thread worked as Alice
    assert server.get(f"/api/session/{final['result']['session_id']}", headers=B).status_code == 404


def test_the_analysis_cache_is_per_principal(server, tmp_path):
    from backend import analysis_cache

    analyse(server, A)
    with principal.use(principal.principal_id("alice")):
        key_a = analysis_cache.file_key(SAMPLE)
        folder_a = analysis_cache.AnalysisCache.directory() if hasattr(analysis_cache, "AnalysisCache") else None
    with principal.use(principal.principal_id("bob")):
        key_b = analysis_cache.file_key(SAMPLE)
    assert key_a != key_b  # the same bytes under two principals are two entries
    entries = [p for p in (tmp_path / "c").rglob("*.json")]
    assert entries and all(f"p-{principal.principal_id('alice')}" in str(p) for p in entries) and folder_a in (None, tmp_path / "c" / f"p-{principal.principal_id('alice')}")


def test_custom_concepts_are_per_principal(server):
    assert server.post("/api/custom-concepts", json={"name": "Rolling buffer cache", "aliases": [], "definition": "x"}, headers=A).status_code == 200
    assert "Rolling buffer cache" in json.dumps(server.get("/api/custom-concepts", headers=A).json())
    assert "Rolling buffer" not in json.dumps(server.get("/api/custom-concepts", headers=B).json())


def test_storage_folders_are_hashes_never_names_or_tokens(server, tmp_path):
    analyse(server, A)
    server.patch("/api/profiles/x", json={"add_known": ["Calculus"]}, headers=B)
    names = {p.name for base in ("s", "p", "c") for p in (tmp_path / base).iterdir()}
    assert names and all(n.startswith("p-") and len(n) == 26 for n in names if n.startswith("p-"))
    blob = b"".join(p.read_bytes() for p in tmp_path.rglob("*") if p.is_file() and p.stat().st_size < 5_000_000)
    assert ALICE.encode() not in blob and BOB.encode() not in blob


def test_the_single_token_mode_is_unchanged_and_uses_the_legacy_folders(tmp_path, monkeypatch):
    monkeypatch.delenv("PREREQAI_API_TOKENS", raising=False)
    monkeypatch.setenv("PREREQAI_API_TOKEN", "single-token-1234")
    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path / "p"))
    monkeypatch.setenv("PREREQAI_AUTH_DIR", str(tmp_path / "a"))
    (tmp_path / "p").mkdir(mode=0o700)
    client = TestClient(app, base_url="http://127.0.0.1:8000")
    headers = {"Authorization": "Bearer single-token-1234"}
    assert client.patch("/api/profiles/me", json={"add_known": ["Calculus"]}, headers=headers).status_code == 200
    assert (tmp_path / "p" / "me.json").is_file()  # the folder itself, as before principals existed
    assert client.get("/api/profiles/me", headers={"Authorization": "Bearer wrong-token-xxxx"}).status_code == 403


def test_a_named_principal_does_not_see_legacy_records_and_the_legacy_token_does_not_see_named_ones(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_API_TOKEN", "single-token-1234")
    monkeypatch.setenv("PREREQAI_API_TOKENS", f"alice:{ALICE}")
    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path / "p"))
    monkeypatch.setenv("PREREQAI_AUTH_DIR", str(tmp_path / "a"))
    (tmp_path / "p").mkdir(mode=0o700)
    client = TestClient(app, base_url="http://127.0.0.1:8000")
    legacy = {"Authorization": "Bearer single-token-1234"}
    client.patch("/api/profiles/old", json={"add_known": ["Calculus"]}, headers=legacy)
    client.patch("/api/profiles/new", json={"add_known": ["Calculus"]}, headers=A)
    assert [p["name"] for p in client.get("/api/profiles", headers=A).json()["profiles"]] == ["new"]
    assert [p["name"] for p in client.get("/api/profiles", headers=legacy).json()["profiles"]] == ["old"]


def test_no_token_mode_is_unchanged(tmp_path, monkeypatch):
    for name in ("PREREQAI_API_TOKEN", "PREREQAI_API_TOKENS", "PREREQAI_REQUIRE_AUTH"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path / "p"))
    (tmp_path / "p").mkdir(mode=0o700)
    client = TestClient(app, base_url="http://127.0.0.1:8000")
    assert client.patch("/api/profiles/me", json={"add_known": ["Calculus"]}).status_code == 200 and (tmp_path / "p" / "me.json").is_file()


def test_isolation_holds_across_processes(tmp_path):
    """Two server processes (separate interpreters, one shared set of folders): a job and a profile made as Alice in one are invisible to Bob in the other."""
    env = {**os.environ, "PREREQAI_API_TOKENS": f"alice:{ALICE},bob:{BOB}", "PREREQAI_PROFILE_DIR": str(tmp_path / "p"), "PREREQAI_JOBS_DIR": str(tmp_path / "j"), "PREREQAI_SESSION_DIR": str(tmp_path / "s"),
           "PREREQAI_AUTH_DIR": str(tmp_path / "a"), "PREREQAI_SLOTS_DIR": str(tmp_path / "sl")}
    (tmp_path / "p").mkdir(mode=0o700)
    code = ("import sys,json\nfrom starlette.testclient import TestClient\nfrom backend.main import app\nc=TestClient(app,base_url='http://127.0.0.1:8000')\n"
            "who,action=sys.argv[1:3]\nh={'Authorization':'Bearer '+who}\n"
            "if action=='write': print(c.patch('/api/profiles/p1',json={'add_known':['Calculus']},headers=h).status_code)\n"
            "else: print(c.get('/api/profiles/p1',headers=h).status_code)\n")

    def run(who, action):
        return subprocess.run([sys.executable, "-c", code, who, action], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120).stdout.strip().splitlines()[-1]

    assert run(ALICE, "write") == "200"
    assert run(ALICE, "read") == "200" and run(BOB, "read") == "404"


def test_the_job_record_stores_the_principal_id_not_the_name(server, tmp_path):
    with open(SAMPLE, "rb") as handle:
        job = server.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}, headers={**A, "Prefer": "respond-async"}).json()["job_id"]
    deadline = time.time() + 60
    while time.time() < deadline and server.get(f"/api/prerequisites/jobs/{job}", headers=A).json()["status"] not in ("succeeded", "failed"):
        time.sleep(0.2)
    record = (tmp_path / "j" / f"{job}.json").read_text()
    assert principal.principal_id("alice") in record and "alice" not in record.replace(principal.principal_id("alice"), "")
    assert analysis_jobs.jobs.get(job) is None  # outside any request there is no principal: the legacy one does not see Alice's job
    assert hashlib  # (the id is a hash; imported for the reader)
