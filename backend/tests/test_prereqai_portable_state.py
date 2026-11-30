"""The slot limit and the wrong-token counters are shared by every worker process even where the system has no flock: the lock-file backend (PREREQAI_PORTABLE_LOCKS=1, also used by itself when neither fcntl nor
msvcrt exists) is exercised with real processes. A run on Windows itself is not part of this file: it simulates the platform by forcing that backend."""
import os
import signal
import subprocess
import sys
import time

import pytest

from backend import analysis_slots, api_auth, filelock

pytestmark = pytest.mark.prereqai


def env_for(tmp_path, **extra):
    return {**os.environ, filelock.PORTABLE_ENV: "1", "TMPDIR": str(tmp_path), "TEMP": str(tmp_path), "TMP": str(tmp_path), analysis_slots.DIR_ENV: str(tmp_path / "slots"), api_auth.DIR_ENV: str(tmp_path / "auth"),
            analysis_slots.SLOTS_ENV: "2", api_auth.MAX_FAILURES_ENV: "3", **extra}


HOLD = ("import sys,time;from backend import analysis_slots as a\n"
        "ok=a.try_acquire();print('got' if ok else 'full',flush=True)\n"
        "time.sleep(float(sys.argv[1])) if ok else None\n")
FAIL = "import sys;from backend import api_auth as a\na.record_failure('9.9.9.9')\nprint(a.retry_after('9.9.9.9'))\n"


def start(code, env, *args):
    return subprocess.Popen([sys.executable, "-c", code, *args], stdout=subprocess.PIPE, text=True, env=env)


def test_the_portable_backend_is_selected_by_the_setting_and_by_the_absence_of_the_system_locks(monkeypatch):
    monkeypatch.delenv(filelock.PORTABLE_ENV, raising=False)
    assert filelock.backend() == ("flock" if filelock.fcntl else "msvcrt")
    monkeypatch.setenv(filelock.PORTABLE_ENV, "1")
    assert filelock.backend() == "excl"
    monkeypatch.delenv(filelock.PORTABLE_ENV)
    monkeypatch.setattr(filelock, "fcntl", None)
    monkeypatch.setattr(filelock, "msvcrt", None)
    assert filelock.backend() == "excl"


def test_processes_share_the_slot_limit_without_flock(tmp_path):
    env = env_for(tmp_path)
    holders = [start(HOLD, env, "6") for _ in range(2)]
    assert [h.stdout.readline().strip() for h in holders] == ["got", "got"]
    third = start(HOLD, env, "0")
    assert third.communicate(timeout=20)[0].strip() == "full"  # the third process finds both slots taken
    [h.communicate(timeout=20) for h in holders]
    fourth = start(HOLD, env, "0")
    assert fourth.communicate(timeout=20)[0].strip() == "got"  # released when the holders ended


def test_a_slot_whose_holder_was_killed_is_recovered(tmp_path):
    env = env_for(tmp_path, **{analysis_slots.SLOTS_ENV: "1"})
    holder = start(HOLD, env, "60")
    assert holder.stdout.readline().strip() == "got"
    assert start(HOLD, env, "0").communicate(timeout=20)[0].strip() == "full"
    os.kill(holder.pid, getattr(signal, "SIGKILL", signal.SIGTERM))  # Windows has no SIGKILL: terminating is as abrupt there
    holder.wait()
    assert start(HOLD, env, "0").communicate(timeout=20)[0].strip() == "got"  # the dead owner's lock file was removed


def test_slot_usage_is_reported_across_processes_without_flock(tmp_path, monkeypatch):
    env = env_for(tmp_path)
    holder = start(HOLD, env, "6")
    assert holder.stdout.readline().strip() == "got"
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert analysis_slots.active() == 1
    holder.communicate(timeout=20)
    assert analysis_slots.active() == 0


def test_wrong_token_counters_are_shared_by_processes_without_flock(tmp_path):
    env = env_for(tmp_path)
    seen = [int(start(FAIL, env).communicate(timeout=20)[0].strip()) for _ in range(3)]
    assert seen[:2] == [0, 0] and seen[2] > 0  # the third failure, in the third process, reaches the limit of 3


def test_concurrent_failures_are_all_counted(tmp_path):
    env = env_for(tmp_path, **{api_auth.MAX_FAILURES_ENV: "50"})
    procs = [start(FAIL, env) for _ in range(12)]
    [p.communicate(timeout=30) for p in procs]
    code = "from backend import api_auth as a\nimport json\nprint(list(a._state_snapshot().values())[0][0])\n"
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=20).stdout.strip()
    assert out == "12"


def test_a_stale_lock_file_of_a_dead_process_is_removed_and_a_live_one_is_not(tmp_path, monkeypatch):
    monkeypatch.setenv(filelock.PORTABLE_ENV, "1")
    name = str(tmp_path / "x.lock")
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    (tmp_path / "x.lock.excl").write_text(str(dead.pid))
    held = filelock.try_lock(name)
    assert held is not None and filelock.holder_pid(name) == os.getpid()
    assert filelock.try_lock(name) is None  # our own live lock is not taken again
    held.release()
    assert not (tmp_path / "x.lock.excl").exists()


def test_the_exclusive_backend_still_serialises_locked_blocks(tmp_path, monkeypatch):
    monkeypatch.setenv(filelock.PORTABLE_ENV, "1")
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    code = ("import sys,time;from backend.filelock import locked\n"
            "with locked(sys.argv[1]):\n print('in',flush=True);time.sleep(0.5)\n")
    env = env_for(tmp_path)
    started = time.time()
    procs = [start(code, env, str(tmp_path / "d.json")) for _ in range(2)]
    [p.communicate(timeout=30) for p in procs]
    assert time.time() - started >= 0.95
