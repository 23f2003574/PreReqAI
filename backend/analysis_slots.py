"""A bound on how many analyses run at the same time across ALL server worker processes on this computer.

Each upload starts a PDF worker process that may use up to PREREQAI_PARSE_MEMORY_MB of memory and a CPU for PREREQAI_PARSE_SECONDS, so an unbounded number of simultaneous uploads can exhaust the
machine whatever the per-file limits say. PREREQAI_MAX_CONCURRENT_ANALYSES sets the number allowed at once (default: the number of CPUs, at most 4, at least 1; a value that is not a positive whole
number is ignored). A request that finds every slot taken is not queued: it is refused at once with 503 and Retry-After, so a client can back off and no request waits holding a connection.

Each slot is a small lock file (in PREREQAI_SLOTS_DIR, default a per-user `prereqai-slots-*` folder of the temporary directory) held with an exclusive non-blocking operating-system lock for as long as the analysis runs, so
the limit is shared by every worker (`--workers N` no longer allows N times the limit), taking the last slot is atomic (two processes cannot both get it) and the system frees a slot when its process dies, so a crashed
worker never keeps capacity. Where the system has no flock (Windows, or PREREQAI_PORTABLE_LOCKS=1) each slot is a lock file created exclusively and holding its owner's process id, which another process removes once the owner has died (backend/filelock.py), so the limit stays shared by every worker everywhere."""
import os
import tempfile
import threading
from pathlib import Path

from backend import filelock
from backend.private_dir import private_dir

SLOTS_ENV, DIR_ENV = "PREREQAI_MAX_CONCURRENT_ANALYSES", "PREREQAI_SLOTS_DIR"
RETRY_AFTER_SECONDS = 5
_lock = threading.Lock()
_held = []  # open slot files this process holds, one per running analysis


def limit():
    """How many analyses may run at once under the current settings."""
    try:
        wanted = int((os.environ.get(SLOTS_ENV) or "").strip())
    except ValueError:
        wanted = 0
    return wanted if wanted >= 1 else max(1, min(4, os.cpu_count() or 1))


def misconfiguration():
    """A warning when PREREQAI_MAX_CONCURRENT_ANALYSES is set to something unusable (the default limit then applies silently); None when it is unset, blank or a whole number of at least 1."""
    value = (os.environ.get(SLOTS_ENV) or "").strip()
    if value and not (value.isdigit() and int(value) >= 1):
        return f"{SLOTS_ENV}={value!r} is not a whole number of at least 1, so the default limit of {limit()} concurrent analyses applies."
    return None


def _directory():
    configured = (os.environ.get(DIR_ENV) or "").strip()
    owner = os.getuid() if hasattr(os, "getuid") else os.environ.get("USERNAME", "user")
    return private_dir(Path(configured) if configured else Path(tempfile.gettempdir()) / f"prereqai-slots-{owner}")  # UnsafeDirectory (an OSError) when another user could control it


def _take(number):
    """The slot `number` as a held lock with the holder's process id recorded in it, or None when another analysis (in any process) holds it."""
    held = filelock.try_lock(str(_directory() / f"slot-{number}.lock"))
    if held is not None:
        held.write_pid()
    return held


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:  # no permission to signal it: it exists
        return True
    return True


def try_acquire():
    """True when a slot was free and is now held (the caller must `release` it); False when every slot is taken."""
    with _lock:
        for number in range(limit()):
            held = _take(number)
            if held is not None:
                _held.append(held)
                return True
        return False


def release():
    with _lock:
        if _held:
            held = _held.pop()
            held.clear_pid()  # no holder named any more
            held.release()  # the system (or the removed lock file) frees the slot


def active():
    """How many slots are in use right now, by any process. It only reads the process id each holder writes in its slot file (and checks that process is alive, so a crashed holder's leftover id counts for nothing); it
    never takes a lock, so asking can never make another process's `try_acquire` fail."""
    with _lock:
        busy, folder = 0, _directory()  # an unusable folder raises OSError here, so the caller can tell "unknown" from "none"
        for number in range(max(limit(), len(_held))):
            pid = filelock.holder_pid(str(folder / f"slot-{number}.lock"))
            busy += bool(pid) and _alive(pid)
        return busy
