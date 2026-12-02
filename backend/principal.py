"""Who a request belongs to, and where that principal's data lives.

PREREQAI_API_TOKENS=name:token,name:token gives every learner (or tenant) a name and a token of their own. The token check (backend/api_auth.py) resolves a valid token to its principal; the profile, session, job and analysis-cache
storage of a principal is a folder named by a hash of the name (`p-<24 hex>`), so one principal's files are never where another's lookups go, and a resource of another principal answers 404 exactly like one that does not exist.
The name is never part of a path, a log line or a record, and neither is a token. Where no named token was used (no token configured, PREREQAI_API_TOKEN alone, or that token while named ones also exist) the principal is "" and the
storage is the configured folder itself, as before: records written before principals existed stay where they were and belong to that legacy principal only (a named principal never sees them; there is no migration to a named one)."""
import contextlib
import contextvars
import hashlib
import re
from pathlib import Path

_current = contextvars.ContextVar("prereqai_principal", default="")
NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")


def current():
    """The principal id of the request being served ('' for the legacy / unauthenticated principal)."""
    return _current.get()


def principal_id(name):
    """The stable, non-reversible id of a principal name (length-prefixed, so no two different names can hash the same input)."""
    data = f"prereqai-principal-v1\0{len(name)}\0{name}".encode("utf-8")
    return hashlib.sha256(data).hexdigest()[:24]


@contextlib.contextmanager
def use(principal):
    marker = _current.set(principal or "")
    try:
        yield
    finally:
        _current.reset(marker)


def set_current(principal):
    """Binds the principal for the rest of this context; returns the marker `reset` needs (the middleware resets it when the request ends)."""
    return _current.set(principal or "")


def reset(marker):
    _current.reset(marker)


def namespaced(base):
    """`base` (a folder or None) for the current principal: the folder itself for the legacy principal, else its own private subfolder (created on demand)."""
    if base is None or not current():
        return base
    path = Path(base) / f"p-{current()}"
    try:
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
    except OSError:
        pass
    return path
