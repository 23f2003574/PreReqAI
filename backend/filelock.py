"""Portable cross-process file locking for PreReqAI's read-modify-write files (learner profiles, saved sessions, the analysis cache).

`locked(path)` holds an exclusive lock for the file at `path` for the duration of a `with` block: a thread lock (so threads of one process queue, and the same thread may nest the
block again) and, on top of it, an operating-system lock on a sibling `.<name>.lock` file, so other processes (several server workers, the CLI beside the server) queue too. The
lock is released when the block ends however it ends (an exception, an interrupt), and by the system if the process dies, so it cannot be left held. Waiting longer than
`timeout` seconds raises LockTimeout (an OSError) instead of blocking for ever. POSIX uses fcntl.flock; Windows uses msvcrt.locking, (the continuous-integration jobs run it on Windows and macOS as well). The lock files do not clutter the data directories: they live in a per-user folder of the system temporary directory, named by a hash of the data file's absolute path (empty, safe to delete when nothing is running)."""
import contextlib
import hashlib
import logging
import os
import tempfile
import threading
import time
from pathlib import Path

from backend.private_dir import open_private, private_dir

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None  # type: ignore[assignment]
try:
    import msvcrt
except ImportError:  # POSIX
    msvcrt = None  # type: ignore[assignment]

MSVCRT_LOCK_OFFSET = 1 << 20  # where the Windows byte-range lock is taken (see _try_os_lock)
PORTABLE_ENV = "PREREQAI_PORTABLE_LOCKS"  # 1 forces the lock-file backend below (a system without flock or msvcrt uses it by itself)

_log = logging.getLogger("prereqai.filelock")
DEFAULT_TIMEOUT = 30.0
_POLL = 0.01
_registry_guard = threading.Lock()
_thread_locks: dict = {}  # lock file path -> [RLock, depth owned by the current holder, open file or None]


class LockTimeout(OSError):
    """The lock was not available within the timeout."""


def lock_path(path):
    """The lock file of the data file at `path`: in a private per-user folder of the temporary directory, named by the hash of the data file's absolute path."""
    owner = os.getuid() if hasattr(os, "getuid") else os.environ.get("USERNAME", "user")
    folder = private_dir(Path(tempfile.gettempdir()) / f"prereqai-locks-{owner}")  # UnsafeDirectory when another user could control it
    return folder / (hashlib.sha256(str(Path(path).resolve()).encode("utf-8")).hexdigest()[:40] + ".lock")  # resolved, so a symlinked alias of a data file takes the same lock


def _try_os_lock(handle):
    """True when the exclusive operating-system lock was taken, False when another process holds it."""
    try:
        if fcntl is not None:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        else:
            handle.seek(MSVCRT_LOCK_OFFSET)  # Windows byte-range locks are mandatory: the owner's process id lives at offset 0, so the locked byte is far past it and other processes can still read the id
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        return True
    except OSError:
        return False


def _release_os_lock(handle):
    try:
        if fcntl is not None:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        else:
            handle.seek(MSVCRT_LOCK_OFFSET)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    finally:
        handle.close()


def backend():
    """'flock' (POSIX), 'msvcrt' (Windows) or 'excl': a lock file created exclusively and holding its owner's process id, which every system supports and which a dead owner's leftover cannot hold (see _try_excl)."""
    if (os.environ.get(PORTABLE_ENV) or "").strip().lower() in ("1", "true", "yes", "on"):
        return "excl"
    return "flock" if fcntl is not None else "msvcrt" if msvcrt is not None else "excl"


try:  # imported here, not inside the probe: the tests replace os.name, and ctypes decides what to load by it
    import ctypes
    from ctypes import wintypes
except ImportError:  # a Python built without ctypes: the Windows probe is then unavailable and every process counts as alive
    ctypes = wintypes = None  # type: ignore[assignment]

def replace_file(source, target, attempts=60):
    """os.replace that survives Windows' refusal (PermissionError, 'access denied') while another process has the target open for reading: it retries for about two seconds, then raises. On POSIX it is os.replace."""
    for number in range(attempts):
        try:
            return os.replace(source, target)
        except PermissionError:
            if os.name != "nt" or number == attempts - 1:
                raise
            time.sleep(0.01 + 0.002 * number)


PROCESS_QUERY_LIMITED_INFORMATION, STILL_ACTIVE, ERROR_ACCESS_DENIED, ERROR_INVALID_PARAMETER = 0x1000, 259, 5, 87


def _windows_api():
    """(OpenProcess, GetExitCodeProcess, CloseHandle, get_last_error) of kernel32; replaced in tests (it exists only on Windows)."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]  # Windows-only ctypes API; this branch runs only on Windows
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    return kernel.OpenProcess, kernel.GetExitCodeProcess, kernel.CloseHandle, ctypes.get_last_error  # type: ignore[attr-defined]  # Windows-only ctypes API; this branch runs only on Windows


def _alive_windows(pid, api=None):
    """Whether process `pid` runs, asked of the Windows API. NEVER os.kill(pid, 0) here: Windows has no signal 0, it sends CTRL_C_EVENT, which interrupted the test run and the server. A running process (exit code STILL_ACTIVE) is
    alive; a terminated one, or a process id no process has (ERROR_INVALID_PARAMETER), is not; a process that exists but cannot be opened (access denied) is assumed alive, the safe reading for a lock; any other failure is too."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    open_process, exit_code, close, last_error = api or _windows_api()
    handle = open_process(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return last_error() != ERROR_INVALID_PARAMETER
    try:
        code = wintypes.DWORD()
        if not exit_code(handle, ctypes.byref(code)):
            return True
        return code.value == STILL_ACTIVE
    finally:
        close(handle)


def alive(pid):
    """Whether process `pid` is running: a signal-0 probe on POSIX, the process API on Windows (see `_alive_windows`). An unknown state counts as alive, so a lock is never taken from a live owner."""
    if os.name == "nt":
        try:
            return _alive_windows(pid)
        except (OSError, AttributeError, ValueError):
            return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return True
    return True


class Held:
    """A lock taken without waiting (`try_lock`): `release()` gives it up. The holder's process id is recorded where `holder_pid` finds it."""

    def __init__(self, kind, handle=None, path=None):
        self.kind, self.handle, self.path = kind, handle, path

    def write_pid(self):
        if self.handle is not None:  # an operating-system lock leaves the file in place: the owner is written into it
            self.handle.seek(0)
            self.handle.truncate(0)
            self.handle.write(str(os.getpid()).encode())
            self.handle.flush()

    def clear_pid(self):
        if self.handle is not None:
            self.handle.seek(0)
            self.handle.truncate(0)

    def release(self):
        if self.kind == "excl":
            if _read_pid(self.path) == os.getpid():
                try:
                    unlink_retrying(self.path)
                except OSError:
                    _log.warning("could not remove the lock file %s on release", os.path.basename(self.path))
        else:
            _release_os_lock(self.handle)


def _read_pid(path):
    try:
        return int(Path(path).read_text().strip() or 0) or None
    except (OSError, ValueError):
        return None


def holder_pid(name):
    """The process id recorded by the holder of the lock at `name` (None when nobody wrote one)."""
    return _read_pid(f"{name}.excl" if backend() == "excl" else name)


def unlink_retrying(path, attempts=60):
    """os.unlink that survives Windows' refusal while another process has the file open (the pid readers of contenders): retries for about two seconds. FileNotFoundError counts as done; other failures are raised after the last try."""
    for number in range(attempts):
        try:
            os.unlink(path)
            return True
        except FileNotFoundError:
            return True
        except PermissionError:
            if os.name != "nt" or number == attempts - 1:
                raise
            time.sleep(0.01 + 0.002 * number)
    return False


def _reclaim_stale(path):
    """Removes the lock file of an owner that is no longer running; True when the file is gone and taking the lock may be tried again. An empty file is a lock being written: left alone unless it is old.
    Reclaims are serialised by a short-lived guard file (created exclusively), and the owner is read again under it: without that, two contenders that both saw a dead owner could remove a lock a third had taken
    in between (the file renamed aside was then put back, but another process could take the free name meanwhile, and two processes held the lock at once: 9 of 12 concurrent updates were counted on Windows)."""
    owner = _read_pid(path)
    if owner is None:
        try:
            if time.time() - os.stat(path).st_mtime < 2.0:
                return False
        except OSError:
            return True
    elif owner == os.getpid() or alive(owner):
        return False
    guard = f"{path}.reclaim"
    try:
        descriptor = open_private(guard, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
    except PermissionError:
        if not _denied_means_busy():
            raise
        return False  # another contender is removing the guard: try again
    except FileExistsError:
        try:
            if time.time() - os.stat(guard).st_mtime > 10.0:  # a guard is held for microseconds: an old one was left by a process that died inside it
                os.unlink(guard)
        except OSError:
            pass
        return False
    os.close(descriptor)
    try:
        again = _read_pid(path)
        if again != owner:  # replaced (or removed) since it was judged stale: not ours to remove
            return not os.path.exists(path)
        try:
            unlink_retrying(path)
        except OSError:
            _log.warning("could not remove the stale lock file %s", os.path.basename(path))
            return False
        return True
    finally:
        try:
            os.unlink(guard)
        except OSError:
            pass


def _denied_means_busy():
    """Whether a refused exclusive create (PermissionError) means "busy, try again" rather than a real permission problem: true on Windows, where a lock file that was just unlinked stays as a delete-pending name until its last handle closes."""
    return os.name == "nt"


def _try_excl(name):
    path = f"{name}.excl"
    for _ in range(3):
        try:
            descriptor = open_private(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
        except PermissionError:
            if not _denied_means_busy():
                raise
            return None  # Windows answers "access denied" for a name whose deletion is still pending: the lock is being released or reclaimed, so it is busy for now
        except FileExistsError:
            if _reclaim_stale(path):
                continue
            return None
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(str(os.getpid()).encode())
        return Held("excl", path=path)
    return None


def try_lock(name):
    """The lock on the file `name` as a Held when nobody holds it, else None; never waits. Where the system has an operating-system lock it is used (released by the system when the process dies); elsewhere a lock file
    holding the owner's process id is created exclusively, and a file whose owner has died is removed, so a crashed holder never keeps the lock."""
    if backend() == "excl":
        return _try_excl(name)
    handle = os.fdopen(open_private(name), "r+b")
    if not _try_os_lock(handle):
        handle.close()
        return None
    if not _same_file(handle, name):  # the file was deleted or replaced while this process waited: a lock on it excludes nobody
        _release_os_lock(handle)
        return None
    return Held(backend(), handle=handle)


def _same_file(handle, name):
    """Whether the lock file still at `name` is the one `handle` holds."""
    try:
        now, held = os.stat(name), os.fstat(handle.fileno())
    except OSError:
        return False
    return (now.st_ino, now.st_dev) == (held.st_ino, held.st_dev) or os.name == "nt"


def _acquire(name, path, timeout, deadline):
    while True:
        held = try_lock(name)
        if held is not None:
            return held
        if time.monotonic() >= deadline:
            raise LockTimeout(f"could not lock {path} within {timeout:g} seconds (another process holds it)")
        time.sleep(_POLL)


@contextlib.contextmanager
def locked(path, timeout=DEFAULT_TIMEOUT):
    """Exclusive access to the file at `path` for this block, across threads and processes; nesting in one thread is fine."""
    name = str(lock_path(path))
    with _registry_guard:
        entry = _thread_locks.setdefault(name, [threading.RLock(), 0, None])
    deadline = time.monotonic() + timeout
    if not entry[0].acquire(timeout=timeout):
        raise LockTimeout(f"could not lock {path} within {timeout:g} seconds (another thread holds it)")
    try:
        if entry[1] == 0:  # the outermost entry of this thread takes the operating-system lock
            entry[2] = _acquire(name, path, timeout, deadline)
        entry[1] += 1
        try:
            yield
        finally:
            entry[1] -= 1
            if entry[1] == 0:
                held, entry[2] = entry[2], None
                held.release()
    finally:
        entry[0].release()
