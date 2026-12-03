"""Mutual exclusion of the lock-file backend under real contention, and the reclaim of a dead owner's lock (Windows lost 3 of 12 concurrent updates when two contenders reclaimed the same stale lock)."""
import os
import subprocess
import sys

import pytest

from backend import filelock

pytestmark = [pytest.mark.prereqai, pytest.mark.usefixtures("hang_guard")]

WORKER = ("import sys\nfrom pathlib import Path\nfrom backend import filelock\n"
          "target = sys.argv[1]\n"
          "for _ in range(int(sys.argv[2])):\n"
          "    with filelock.locked(target):\n"
          "        value = int(Path(target).read_text() or 0)\n"
          "        Path(target).write_text(str(value + 1))\n")


def test_sixteen_processes_lose_no_increment(tmp_path):
    target = tmp_path / "counter.txt"
    target.write_text("0")
    env = {**os.environ, filelock.PORTABLE_ENV: "1", "TMPDIR": str(tmp_path), "TEMP": str(tmp_path), "TMP": str(tmp_path)}
    processes = [subprocess.Popen([sys.executable, "-c", WORKER, str(target), "200"], env=env) for _ in range(16)]
    assert [p.wait(timeout=240) for p in processes] == [0] * 16
    assert int(target.read_text()) == 16 * 200


def test_two_contenders_that_judged_a_dead_owner_stale_cannot_both_end_up_holding_the_lock(tmp_path, monkeypatch):
    monkeypatch.setenv(filelock.PORTABLE_ENV, "1")
    name = str(tmp_path / "x.lock")
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    lock_file = tmp_path / "x.lock.excl"
    lock_file.write_text(str(dead.pid))
    real_alive, taken = filelock.alive, []

    def alive_then_replaced(pid):
        # the first contender is between its liveness check and its removal when another process takes the free name
        if pid == dead.pid and not taken:
            taken.append(True)
            lock_file.unlink()
            lock_file.write_text(str(os.getpid() + 1))  # a different, live owner
            return False
        return real_alive(pid)

    monkeypatch.setattr(filelock, "alive", alive_then_replaced)
    monkeypatch.setattr(filelock, "_read_pid", lambda path, _read=filelock._read_pid: _read(path))
    assert filelock.try_lock(name) is None  # the lock now belongs to somebody else
    assert lock_file.read_text() == str(os.getpid() + 1)  # and was not removed


def test_a_stale_reclaim_guard_is_cleared_and_a_fresh_one_is_respected(tmp_path, monkeypatch):
    monkeypatch.setenv(filelock.PORTABLE_ENV, "1")
    name = str(tmp_path / "y.lock")
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    (tmp_path / "y.lock.excl").write_text(str(dead.pid))
    guard = tmp_path / "y.lock.excl.reclaim"
    guard.write_text("")
    assert filelock.try_lock(name) is None  # another contender is reclaiming right now
    old = guard.stat().st_mtime - 60
    os.utime(guard, (old, old))
    assert filelock.try_lock(name) is None  # the abandoned guard is cleared on this attempt ...
    held = filelock.try_lock(name)  # ... and the next one reclaims the dead owner's lock
    assert held is not None
    held.release()


def test_a_delete_pending_lock_name_is_busy_on_windows_not_an_error(tmp_path, monkeypatch):
    """Windows answers `access denied` (not `file exists`) to an exclusive create of a name whose deletion is pending; that was the crash that failed 5 of 16 stress processes."""
    from backend import filelock

    monkeypatch.setenv(filelock.PORTABLE_ENV, "1")
    real, refusals = filelock.open_private, [2]

    def flaky(path, flags, *args, **kwargs):
        if refusals[0] and str(path).endswith(".excl") and flags & os.O_EXCL:
            refusals[0] -= 1
            raise PermissionError(13, "Permission denied")
        return real(path, flags, *args, **kwargs)

    monkeypatch.setattr(filelock, "open_private", flaky)
    monkeypatch.setattr(filelock, "_denied_means_busy", lambda: True)
    target = tmp_path / "data.json"
    with filelock.locked(target):  # two refusals are retried, then the lock is taken
        assert refusals[0] == 0
    refusals[0] = 1
    monkeypatch.setattr(filelock, "_denied_means_busy", lambda: False)
    with pytest.raises(PermissionError):  # elsewhere a refusal is a real error, not silently retried
        with filelock.locked(target, timeout=2):
            pass
