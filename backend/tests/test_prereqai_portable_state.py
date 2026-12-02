"""The slot limit and the wrong-token counters are shared by every worker process even where the system has no flock: the lock-file backend (PREREQAI_PORTABLE_LOCKS=1, also used by itself when neither fcntl nor
msvcrt exists) is exercised with real processes. A run on Windows itself is not part of this file: it simulates the platform by forcing that backend."""
import os
import signal
import subprocess
import sys
import time

import pytest

from backend import analysis_slots, api_auth, filelock

pytestmark = [pytest.mark.prereqai, pytest.mark.usefixtures("hang_guard")]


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


# -- process liveness on Windows (the Windows API is replaced; the real one runs in the CI `platforms` job) ---------------------------------------------------------------------------------------

class FakeKernel:
    """OpenProcess / GetExitCodeProcess / CloseHandle / GetLastError of a pretend system: {pid: exit code (259 = running) or 'denied'}."""

    def __init__(self, processes):
        self.processes, self.error, self.closed = processes, 0, []

    def api(self):
        def open_process(_access, _inherit, pid):
            state = self.processes.get(pid)
            if state is None:
                self.error = filelock.ERROR_INVALID_PARAMETER
                return 0
            if state == "denied":
                self.error = filelock.ERROR_ACCESS_DENIED
                return 0
            return 1000 + pid

        def exit_code(handle, out):
            out._obj.value = self.processes[handle - 1000]
            return True

        return open_process, exit_code, self.closed.append, lambda: self.error


def test_windows_liveness_running_terminated_unknown_and_inaccessible_processes():
    kernel = FakeKernel({10: filelock.STILL_ACTIVE, 11: 0, 12: "denied"})
    assert filelock._alive_windows(10, kernel.api()) is True
    assert filelock._alive_windows(11, kernel.api()) is False  # terminated: its exit code is not STILL_ACTIVE
    assert filelock._alive_windows(99, kernel.api()) is False  # no such process id
    assert filelock._alive_windows(12, kernel.api()) is True  # exists, cannot be opened: never taken from a possibly live owner
    assert filelock._alive_windows(0, kernel.api()) is False and filelock._alive_windows("x", kernel.api()) is False
    assert kernel.closed == [1010, 1011]  # every handle that was opened was closed


def test_windows_liveness_never_signals_the_process(monkeypatch):
    # os.kill(pid, 0) sends CTRL_C_EVENT on Windows: it interrupted the CI run. The Windows path must not call it at all.
    monkeypatch.setattr(filelock.os, "name", "nt")
    monkeypatch.setattr(filelock.os, "kill", lambda *a: pytest.fail("os.kill was called on the Windows path"))
    monkeypatch.setattr(filelock, "_windows_api", FakeKernel({os.getpid(): filelock.STILL_ACTIVE}).api)
    assert filelock.alive(os.getpid()) is True


def test_an_api_failure_on_windows_counts_as_alive(monkeypatch):
    monkeypatch.setattr(filelock.os, "name", "nt")
    monkeypatch.setattr(filelock, "_windows_api", lambda: (_ for _ in ()).throw(OSError("no kernel32")))
    assert filelock.alive(4242) is True  # unknown is alive: a lock is not stolen on a guess


def test_posix_liveness_is_unchanged():
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    assert filelock.alive(os.getpid()) is True and filelock.alive(dead.pid) is False
    assert analysis_slots._alive(os.getpid()) is True and analysis_slots._alive(dead.pid) is False


def test_a_dead_owner_slot_is_reclaimed_through_the_windows_probe(tmp_path, monkeypatch):
    monkeypatch.setenv(filelock.PORTABLE_ENV, "1")
    name = str(tmp_path / "w.lock")
    (tmp_path / "w.lock.excl").write_text("31337")
    kernel = FakeKernel({31337: 1})
    monkeypatch.setattr(filelock, "alive", lambda pid: filelock._alive_windows(pid, kernel.api()))  # the Windows probe, on this system's file handling
    held = filelock.try_lock(name)
    assert held is not None and filelock.holder_pid(name) == os.getpid()  # the terminated owner's file was replaced
    held.release()


def test_a_live_owner_lock_is_not_reclaimed_through_the_windows_probe(tmp_path, monkeypatch):
    monkeypatch.setenv(filelock.PORTABLE_ENV, "1")
    name = str(tmp_path / "w.lock")
    (tmp_path / "w.lock.excl").write_text("31337")
    kernel = FakeKernel({31337: "denied"})
    monkeypatch.setattr(filelock, "alive", lambda pid: filelock._alive_windows(pid, kernel.api()))
    assert filelock.try_lock(name) is None
    assert (tmp_path / "w.lock.excl").read_text() == "31337"


def test_replace_file_retries_the_access_denied_windows_gives_while_a_reader_has_the_target_open(tmp_path, monkeypatch):
    source, target = tmp_path / "a.tmp", tmp_path / "a.json"
    source.write_text("new")
    real, calls = os.replace, []

    def flaky(src, dst):
        calls.append(1)
        if len(calls) < 4:
            raise PermissionError(5, "Access is denied")
        return real(src, dst)

    monkeypatch.setattr(filelock.os, "replace", flaky)
    monkeypatch.setattr(filelock.os, "name", "nt", raising=False)
    monkeypatch.setattr(filelock.time, "sleep", lambda s: None)
    filelock.replace_file(source, target)
    assert target.read_text() == "new" and len(calls) == 4


def test_replace_file_gives_up_after_its_attempts_and_never_retries_on_posix(tmp_path, monkeypatch):
    source, target = tmp_path / "b.tmp", tmp_path / "b.json"
    source.write_text("x")
    monkeypatch.setattr(filelock.os, "replace", lambda s, d: (_ for _ in ()).throw(PermissionError(5, "denied")))
    monkeypatch.setattr(filelock.time, "sleep", lambda s: None)
    with pytest.raises(PermissionError):
        filelock.replace_file(source, target)  # POSIX: raised at once
    calls = []
    monkeypatch.setattr(filelock.os, "replace", lambda s, d: calls.append(1) or (_ for _ in ()).throw(PermissionError(5, "denied")))
    monkeypatch.setattr(filelock.os, "name", "nt", raising=False)
    with pytest.raises(PermissionError):
        filelock.replace_file(source, target, attempts=5)
    assert len(calls) == 5


def test_the_windows_byte_lock_is_taken_far_past_the_owner_id_so_the_id_stays_readable(monkeypatch):
    """msvcrt locks are mandatory: a lock on byte 0 would make the owner's process id unreadable to every other process (slot counts then read 0 on Windows). The lock position is checked here with a recording stand-in."""
    import io

    calls = []

    class FakeMsvcrt:
        LK_NBLCK, LK_UNLCK = 2, 0

        @staticmethod
        def locking(fileno, mode, size):
            calls.append((handle.tell(), mode, size))

    handle = io.BytesIO()
    handle.fileno = lambda: 0
    monkeypatch.setattr(filelock, "fcntl", None)
    monkeypatch.setattr(filelock, "msvcrt", FakeMsvcrt)
    assert filelock._try_os_lock(handle) is True and calls[-1][0] == filelock.MSVCRT_LOCK_OFFSET > 4096
    handle.close = lambda: None
    filelock._release_os_lock(handle)
    assert calls[-1][0] == filelock.MSVCRT_LOCK_OFFSET


def test_the_owner_id_is_written_at_the_start_whatever_the_lock_position(tmp_path):
    held = filelock.try_lock(str(tmp_path / "x.lock"))
    assert held is not None
    held.write_pid()
    held.handle.seek(filelock.MSVCRT_LOCK_OFFSET) if held.handle else None  # the pointer may be left anywhere by the lock call
    held.write_pid()
    assert filelock.holder_pid(str(tmp_path / "x.lock")) == os.getpid()
    held.clear_pid()
    assert filelock.holder_pid(str(tmp_path / "x.lock")) is None
    held.release()
