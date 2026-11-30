"""Shared-state directories (locks, analysis slots, authentication counters) must be private to this user, and a lock must mean the same file however its path is spelled."""
import os
import subprocess
import sys
import threading
import time

import pytest

from backend import analysis_slots, api_auth, filelock
from backend.private_dir import UnsafeDirectory, private_dir

pytestmark = [pytest.mark.prereqai, pytest.mark.skipif(not hasattr(os, "getuid"), reason="owner and mode checks are POSIX")]


@pytest.fixture
def tmpdir_env(tmp_path, monkeypatch):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    return tmp_path


def test_a_missing_directory_is_created_private(tmp_path):
    made = private_dir(tmp_path / "a" / "b")
    assert made.is_dir() and (made.stat().st_mode & 0o077) == 0


def test_a_world_writable_directory_is_refused(tmp_path):
    shared = tmp_path / "shared"
    shared.mkdir()
    shared.chmod(0o777)
    with pytest.raises(UnsafeDirectory, match="writable by other users"):
        private_dir(shared)


def test_a_symlinked_directory_is_refused(tmp_path):
    real = tmp_path / "real"
    real.mkdir(mode=0o700)
    (tmp_path / "link").symlink_to(real)
    with pytest.raises(UnsafeDirectory, match="symbolic link"):
        private_dir(tmp_path / "link")


def test_a_directory_of_another_user_is_refused(tmp_path, monkeypatch):
    mine = tmp_path / "mine"
    mine.mkdir(mode=0o700)
    monkeypatch.setattr(os, "getuid", lambda: os.stat(mine).st_uid + 1)
    with pytest.raises(UnsafeDirectory, match="another user"):
        private_dir(mine)


def test_a_file_in_place_of_the_directory_is_refused(tmp_path):
    (tmp_path / "f").write_text("x")
    with pytest.raises((UnsafeDirectory, OSError)):
        private_dir(tmp_path / "f")


def test_the_lock_directory_must_be_private(tmpdir_env):
    folder = tmpdir_env / f"prereqai-locks-{os.getuid()}"
    folder.mkdir()
    folder.chmod(0o777)
    with pytest.raises(UnsafeDirectory):
        with filelock.locked(tmpdir_env / "data.json"):
            pass


def test_the_slot_directory_must_be_private(tmpdir_env, monkeypatch):
    monkeypatch.delenv(analysis_slots.DIR_ENV, raising=False)
    folder = tmpdir_env / f"prereqai-slots-{os.getuid()}"
    folder.mkdir()
    folder.chmod(0o777)
    with pytest.raises(UnsafeDirectory):
        analysis_slots.try_acquire()


def test_wrong_tokens_are_still_counted_in_this_process_when_the_shared_directory_is_unsafe(tmpdir_env, monkeypatch, caplog):
    monkeypatch.delenv(api_auth.DIR_ENV, raising=False)
    folder = tmpdir_env / f"prereqai-auth-{os.getuid()}"
    folder.mkdir()
    folder.chmod(0o777)
    api_auth._failures.clear()
    monkeypatch.setenv(api_auth.MAX_FAILURES_ENV, "2")
    with caplog.at_level("ERROR", logger="prereqai.security"):
        api_auth.record_failure("1.2.3.4")
        api_auth.record_failure("1.2.3.4")
    assert api_auth.retry_after("1.2.3.4") > 0 and "writable by other users" in caplog.text
    api_auth._failures.clear()


def test_a_symlinked_alias_of_a_data_file_takes_the_same_lock(tmpdir_env):
    real = tmpdir_env / "real"
    real.mkdir()
    (tmpdir_env / "alias").symlink_to(real)
    assert filelock.lock_path(real / "p.json") == filelock.lock_path(tmpdir_env / "alias" / "p.json")


def test_two_threads_through_a_symlinked_alias_exclude_each_other(tmpdir_env):
    real = tmpdir_env / "real"
    real.mkdir()
    (tmpdir_env / "alias").symlink_to(real)
    inside, overlap = [], []

    def work(path):
        with filelock.locked(path, timeout=10):
            inside.append(1)
            overlap.append(len(inside))
            time.sleep(0.05)
            inside.pop()

    threads = [threading.Thread(target=work, args=(p,)) for p in (real / "p.json", tmpdir_env / "alias" / "p.json", real / "p.json")]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert max(overlap) == 1


def test_a_lock_file_deleted_while_waiting_is_retaken_on_the_file_now_there(tmpdir_env):
    target = tmpdir_env / "d.json"
    name = filelock.lock_path(target)
    holder_ready, release = threading.Event(), threading.Event()
    order = []

    def holder():  # another process, simulated by a raw descriptor on the same file
        import fcntl

        with open(name, "a+b") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            holder_ready.set()
            release.wait(5)
            name.unlink()  # a temporary-directory cleaner removes the file while it is held and the waiter is queued
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    thread = threading.Thread(target=holder)
    thread.start()
    holder_ready.wait(5)

    def waiter():
        with filelock.locked(target, timeout=10):
            order.append(os.stat(name).st_ino)

    w = threading.Thread(target=waiter)
    w.start()
    time.sleep(0.2)
    release.set()
    thread.join()
    w.join(10)
    assert order and name.exists()  # the lock now sits on the file that exists, not on the deleted inode


def test_processes_exclude_each_other_through_the_private_lock_directory(tmpdir_env):
    code = ("import sys,time;from backend.filelock import locked\n"
            "with locked(sys.argv[1]):\n print('in',flush=True);time.sleep(0.6)\n")
    env = {**os.environ, "TMPDIR": str(tmpdir_env)}
    start = time.time()
    procs = [subprocess.Popen([sys.executable, "-c", code, str(tmpdir_env / "x.json")], stdout=subprocess.PIPE, text=True, env=env) for _ in range(2)]
    [p.communicate(timeout=20) for p in procs]
    assert time.time() - start >= 1.1  # the second waited for the first
