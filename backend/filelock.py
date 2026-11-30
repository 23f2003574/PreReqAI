"""Portable cross-process file locking for PreReqAI's read-modify-write files (learner profiles, saved sessions, the analysis cache).

`locked(path)` holds an exclusive lock for the file at `path` for the duration of a `with` block: a thread lock (so threads of one process queue, and the same thread may nest the
block again) and, on top of it, an operating-system lock on a sibling `.<name>.lock` file, so other processes (several server workers, the CLI beside the server) queue too. The
lock is released when the block ends however it ends (an exception, an interrupt), and by the system if the process dies, so it cannot be left held. Waiting longer than
`timeout` seconds raises LockTimeout (an OSError) instead of blocking for ever. POSIX uses fcntl.flock; Windows uses msvcrt.locking, which this project's tests have not run
on (the continuous-integration jobs are Linux). The lock files do not clutter the data directories: they live in a per-user folder of the system temporary directory, named by a hash of the data file's absolute path (empty, safe to delete when nothing is running)."""
import contextlib
import hashlib
import os
import tempfile
import threading
import time
from pathlib import Path

from backend.private_dir import open_private, private_dir

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
try:
    import msvcrt
except ImportError:  # POSIX
    msvcrt = None

PORTABLE_ENV = "PREREQAI_PORTABLE_LOCKS"  # 1 forces the lock-file backend below (a system without flock or msvcrt uses it by itself)

DEFAULT_TIMEOUT = 30.0
_POLL = 0.01
_registry_guard = threading.Lock()
_thread_locks = {}  # lock file path -> [RLock, depth owned by the current holder, open file or None]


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
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        return True
    except OSError:
        return False


def _release_os_lock(handle):
    try:
        if fcntl is not None:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        else:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    finally:
        handle.close()


def backend():
    """'flock' (POSIX), 'msvcrt' (Windows) or 'excl': a lock file created exclusively and holding its owner's process id, which every system supports and which a dead owner's leftover cannot hold (see _try_excl)."""
    if (os.environ.get(PORTABLE_ENV) or "").strip().lower() in ("1", "true", "yes", "on"):
        return "excl"
    return "flock" if fcntl is not None else "msvcrt" if msvcrt is not None else "excl"


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return os.name == "nt"  # Windows cannot probe a process this way: assume it runs, the conservative reading for a lock
    return True


class Held:
    """A lock taken without waiting (`try_lock`): `release()` gives it up. The holder's process id is recorded where `holder_pid` finds it."""

    def __init__(self, kind, handle=None, path=None):
        self.kind, self.handle, self.path = kind, handle, path

    def write_pid(self):
        if self.handle is not None:  # an operating-system lock leaves the file in place: the owner is written into it
            self.handle.truncate(0)
            self.handle.write(str(os.getpid()).encode())
            self.handle.flush()

    def clear_pid(self):
        if self.handle is not None:
            self.handle.truncate(0)

    def release(self):
        if self.kind == "excl":
            if _read_pid(self.path) == os.getpid():
                try:
                    os.unlink(self.path)
                except OSError:
                    pass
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


def _reclaim_stale(path):
    """Removes the lock file of an owner that is no longer running; True when the file is gone and taking the lock may be tried again. An empty file is a lock being written: left alone unless it is old."""
    owner = _read_pid(path)
    if owner is None:
        try:
            if time.time() - os.stat(path).st_mtime < 2.0:
                return False
        except OSError:
            return True
    elif owner == os.getpid() or alive(owner):
        return False
    aside = f"{path}.stale.{os.getpid()}.{threading.get_ident()}"
    try:
        os.rename(path, aside)  # whoever renames it first wins; the others find it gone
    except OSError:
        return True
    if _read_pid(aside) not in (owner, None) and alive(_read_pid(aside) or 0):  # it was replaced by a live owner between the check and the rename: put it back
        try:
            os.link(aside, path)
        except OSError:
            pass
        os.unlink(aside)
        return False
    os.unlink(aside)
    return True


def _try_excl(name):
    path = f"{name}.excl"
    for _ in range(3):
        try:
            descriptor = open_private(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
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
