"""Saved sessions are bounded per learner (PREREQAI_MAX_SAVED_SESSIONS, oldest first) and every learner's expired sessions are swept by whichever request triggers the purge."""
import os
import time

import pytest

from backend import principal
from backend.session.session_manager import SessionManager

pytestmark = pytest.mark.prereqai


@pytest.fixture
def manager(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path))
    monkeypatch.delenv(SessionManager.MAX_SAVED_ENV, raising=False)
    monkeypatch.delenv("PREREQAI_SESSION_MAX_AGE_DAYS", raising=False)
    return SessionManager()


def make(manager, learner, count, spacing=1.0):
    ids = []
    with principal.use(learner):
        for i in range(count):
            session = manager.create(f"paper {learner} {i}")
            path = manager._path(session.session_id)
            stamp = time.time() - (count - i) * spacing  # created in order, oldest first
            os.utime(path, (stamp, stamp))
            ids.append(session.session_id)
    return ids


def files(tmp_path, learner=""):
    folder = tmp_path / f"p-{learner}" if learner else tmp_path
    return sorted(p.stem for p in folder.glob("*.session")) if folder.is_dir() else []


def test_the_default_limit_is_two_hundred_and_a_bad_value_falls_back_to_it(monkeypatch):
    monkeypatch.delenv(SessionManager.MAX_SAVED_ENV, raising=False)
    assert SessionManager.max_saved() == 200
    for value in ("", "abc", "-5", "1.5"):
        monkeypatch.setenv(SessionManager.MAX_SAVED_ENV, value)
        assert SessionManager.max_saved() == 200
    monkeypatch.setenv(SessionManager.MAX_SAVED_ENV, "7")
    assert SessionManager.max_saved() == 7
    monkeypatch.setenv(SessionManager.MAX_SAVED_ENV, "0")
    assert SessionManager.max_saved() == 0


def test_the_oldest_sessions_go_first_and_the_newest_stay(manager, tmp_path, monkeypatch):
    monkeypatch.setenv(SessionManager.MAX_SAVED_ENV, "3")
    ids = make(manager, "", 3)
    with principal.use(""):
        newest = manager.create("one more").session_id
    kept = files(tmp_path)
    assert len(kept) == 3 and newest in kept and ids[0] not in kept and ids[1] in kept and ids[2] in kept


def test_the_session_just_created_is_never_the_one_evicted(manager, tmp_path, monkeypatch):
    monkeypatch.setenv(SessionManager.MAX_SAVED_ENV, "1")
    first = make(manager, "", 1)[0]
    os.utime(manager._path(first), (time.time() + 1000, time.time() + 1000))  # the existing one looks newer than the new one
    with principal.use(""):
        created = manager.create("new").session_id
    assert created in files(tmp_path)


def test_zero_means_unlimited(manager, tmp_path, monkeypatch):
    monkeypatch.setenv(SessionManager.MAX_SAVED_ENV, "0")
    make(manager, "", 5)
    assert len(files(tmp_path)) == 5


def test_the_limit_is_per_learner_and_one_learner_never_evicts_anothers_sessions(manager, tmp_path, monkeypatch):
    monkeypatch.setenv(SessionManager.MAX_SAVED_ENV, "2")
    alice, bob = principal.principal_id("alice"), principal.principal_id("bob")
    bob_ids = make(manager, bob, 2)
    make(manager, alice, 5)
    assert len(files(tmp_path, alice)) == 2 and files(tmp_path, bob) == sorted(bob_ids)


def test_an_evicted_session_is_gone_from_memory_too(manager, tmp_path, monkeypatch):
    monkeypatch.setenv(SessionManager.MAX_SAVED_ENV, "2")
    ids = make(manager, "", 3)
    with principal.use(""):
        assert manager.get(ids[0]) is None and manager.get(ids[2]) is not None and ids[0] not in manager.sessions


def test_an_idle_learners_expired_sessions_are_swept_when_another_learner_triggers_the_purge(manager, tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_MAX_AGE_DAYS", "1")
    alice, bob = principal.principal_id("alice"), principal.principal_id("bob")
    old = make(manager, alice, 2)
    for session_id in old:
        with principal.use(alice):
            stamp = time.time() - 3 * 86400
            os.utime(manager._path(session_id), (stamp, stamp))
    fresh = make(manager, alice, 1)
    with principal.use(bob):
        assert manager.purge_expired() == 2  # Bob's request removed Alice's expired files
    assert files(tmp_path, alice) == fresh
    leftovers = (tmp_path / f"p-{alice}" / "x.tmp")
    leftovers.write_text("x")
    os.utime(leftovers, (time.time() - 3 * 86400,) * 2)
    with principal.use(bob):
        assert manager.purge_expired() == 1 and not leftovers.exists()


def test_the_purge_ignores_foreign_folders_and_works_without_a_session_folder(manager, tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_MAX_AGE_DAYS", "1")
    (tmp_path / "other").mkdir()
    keep = tmp_path / "other" / "a.session"
    keep.write_text("x")
    os.utime(keep, (time.time() - 9 * 86400,) * 2)
    assert manager.purge_expired() == 0 and keep.exists()  # not a learner folder (p-<hash>)
    monkeypatch.delenv("PREREQAI_SESSION_DIR")
    assert SessionManager().purge_expired() == 0 and SessionManager().enforce_saved_limit() == 0


def test_an_unlimited_default_server_flow_still_creates_reads_and_lists(manager):
    with principal.use(""):
        session = manager.create("paper")
        assert manager.get(session.session_id) is not None and session.session_id in {s.session_id for s in manager.list()}
