"""Request budgets for the expensive routes: starting an analysis, asking the tutor a question and importing a profile.

Each class has a budget of N requests per sliding window (PREREQAI_RATE_ANALYZE, PREREQAI_RATE_QUESTION, PREREQAI_RATE_IMPORT; PREREQAI_RATE_WINDOW_SECONDS, default 60). A class with no budget set is not limited when authentication is not required (local use and the test suite are unchanged); with PREREQAI_REQUIRE_AUTH=1 (the container) each class has a documented default (DEFAULTS), and an
explicit 0 opts a class out. Besides analyses, tutor questions and profile imports, the budgets cover diagnostic questions and answers, paper-quiz answers, review answers and grading and plan starts. The N+1th request in a window answers 429 with Retry-After (the seconds until the oldest counted request leaves the window).

A request is counted against its client address (the connection's peer, or the last X-Forwarded-For entry only with PREREQAI_TRUSTED_PROXY, as for the token throttle in backend/api_auth.py: a header a client writes is never trusted
otherwise) together with a digest of the bearer token it presented. The middleware sits behind the token check, so a request with a wrong token is refused before it is counted: abuse with invalid tokens cannot use up the budget of
people using the valid one. The counters are shared by every server worker process on this computer (backend/filelock.py, portable), hold at most MAX_KEYS clients, and hold no address or token, only hashes. /health and every other
route are never limited. If the shared file cannot be used that is logged and this process's counters are used."""
import contextlib
import hashlib
import json
import logging
import os
import re
import tempfile
import threading
import time
from pathlib import Path

from backend.filelock import locked, replace_file
from backend.private_dir import private_dir

CLASSES = {"analyze": "PREREQAI_RATE_ANALYZE", "question": "PREREQAI_RATE_QUESTION", "import": "PREREQAI_RATE_IMPORT", "diagnostic": "PREREQAI_RATE_DIAGNOSTIC", "quiz_answer": "PREREQAI_RATE_QUIZ_ANSWER",
           "review_grade": "PREREQAI_RATE_REVIEW_GRADE", "plan_start": "PREREQAI_RATE_PLAN_START"}
DEFAULTS = {"analyze": 10, "question": 30, "import": 10, "diagnostic": 120, "quiz_answer": 120, "review_grade": 120, "plan_start": 30}  # requests per window that apply when PREREQAI_REQUIRE_AUTH=1 and the class sets none; 0 opts out
WINDOW_ENV, DIR_ENV = "PREREQAI_RATE_WINDOW_SECONDS", "PREREQAI_RATE_DIR"
DEFAULT_WINDOW, MAX_KEYS = 60.0, 4096
_log = logging.getLogger("prereqai.ratelimit")
_local: dict = {}
_local_lock = threading.Lock()
_clock = time.time  # replaced in tests
_ROUTES = (("POST", re.compile(r"/api/prerequisites/analyze"), "analyze"), ("POST", re.compile(r"/api/session/[^/]+/question"), "question"), ("POST", re.compile(r"/api/profiles/[^/]+/import"), "import"),
           ("GET", re.compile(r"/api/session/[^/]+/diagnostic/question"), "diagnostic"), ("POST", re.compile(r"/api/session/[^/]+/diagnostic/answer"), "diagnostic"),
           ("POST", re.compile(r"/api/session/[^/]+/paper-quiz/answer"), "quiz_answer"), ("POST", re.compile(r"/api/review/(?:answer|grade)"), "review_grade"), ("POST", re.compile(r"/api/session/[^/]+/plan-start"), "plan_start"))


def classify(method, path):
    """The budget class of a request, or None. The path is normalised (repeated and trailing slashes) so a spelling variant cannot step outside its budget."""
    path = re.sub(r"/+", "/", path).rstrip("/")
    return next((name for verb, pattern, name in _ROUTES if verb == method and pattern.fullmatch(path)), None)


def limit(klass):
    """Requests allowed per window for `klass` (0: not limited). A class that sets nothing (or something unusable) is unlimited for local use and has its DEFAULTS budget when PREREQAI_REQUIRE_AUTH is on (the container's setting);
    an explicit 0 is the operator's deliberate opt-out and always means unlimited."""
    from backend.api_auth import auth_required

    fallback = DEFAULTS[klass] if auth_required() else 0
    value = (os.environ.get(CLASSES[klass]) or "").strip()
    if not value:
        return fallback
    try:
        return max(0, int(float(value)))
    except ValueError:
        return fallback


def window():
    try:
        value = float((os.environ.get(WINDOW_ENV) or "").strip())
    except ValueError:
        return DEFAULT_WINDOW
    return value if value > 0 else DEFAULT_WINDOW


def misconfiguration():
    """Warnings for budget settings that are set but unusable (they would otherwise leave the route unlimited without a word)."""
    found = []
    for name in (*CLASSES.values(), WINDOW_ENV):
        value = (os.environ.get(name) or "").strip()
        try:
            ok = value == "" or float(value) >= 0
        except ValueError:
            ok = False
        if not ok:
            found.append(f"{name}={value!r} is not a non-negative number, so it is ignored.")
    return found


def _store_file():
    configured = (os.environ.get(DIR_ENV) or "").strip()
    owner = os.getuid() if hasattr(os, "getuid") else os.environ.get("USERNAME", "user")
    return private_dir(Path(configured) if configured else Path(tempfile.gettempdir()) / f"prereqai-rate-{owner}") / "rate.json"


def _key(klass, client, credential):
    return hashlib.sha256(f"{klass}|{client}|{credential}".encode("utf-8", "replace")).hexdigest()[:24]


@contextlib.contextmanager
def _state():
    with contextlib.ExitStack() as stack:
        path = None
        try:
            path = _store_file()
            stack.enter_context(locked(path, timeout=5))
        except OSError as error:
            path = None
            _log.error("the shared rate-limit file cannot be used (%s): counting requests in this process only", error)
        if path is None:
            _local_lock.acquire()
            stack.callback(_local_lock.release)
            data = _local
        else:
            try:
                loaded = json.loads(path.read_bytes() or b"{}")
            except (OSError, ValueError):
                loaded = {}
            data = {k: [t for t in v if isinstance(t, (int, float))] for k, v in loaded.items() if isinstance(k, str) and isinstance(v, list)} if isinstance(loaded, dict) else {}
        yield data
        if path is not None:
            while len(data) > MAX_KEYS:  # the clients whose latest request is oldest go first
                del data[min(data, key=lambda k: data[k][-1] if data[k] else 0)]
            temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
            temp.write_bytes(json.dumps(data).encode())
            replace_file(temp, path)


def hit(klass, client, credential=""):
    """Counts one request of `klass` from `client` and returns 0 when it is within budget, else the whole seconds (at least 1) until it would be; a refused request is not counted."""
    allowed, span = limit(klass), window()
    if not allowed:
        return 0
    now, key = _clock(), _key(klass, client, credential)
    with _state() as data:
        for stale in [k for k, stamps in data.items() if not stamps or now - stamps[-1] >= span]:
            del data[stale]
        recent = [t for t in data.get(key, []) if now - t < span]
        if len(recent) >= allowed:
            data[key] = recent
            return max(1, int(recent[0] + span - now + 0.999))
        data[key] = [*recent, now]
        return 0


class RateLimitMiddleware:
    """A pure ASGI middleware; it belongs behind ApiTokenMiddleware (see backend/main.py)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        klass = classify(scope["method"], scope["path"]) if scope["type"] == "http" else None
        if klass is None or not limit(klass):
            return await self.app(scope, receive, send)
        from backend.api_auth import client_address

        from backend import principal

        authorization = next((value.decode("latin-1") for key, value in scope["headers"] if key.lower() == b"authorization"), "")
        credential = f"principal:{principal.current()}" if principal.current() else (hashlib.sha256(authorization.encode("latin-1", "replace")).hexdigest()[:16] if authorization else "")  # a named principal's budget is its own, wherever it connects from
        wait = hit(klass, "" if principal.current() else client_address(scope), credential)
        if not wait:
            return await self.app(scope, receive, send)
        from backend.observability import log_event

        log_event("rate_limited", level=logging.WARNING, route_class=klass)
        body = json.dumps({"status": "failure", "stage": "rate_limit", "detail": f"Too many {klass} requests from this client; wait {wait} seconds.", "hint": f"Try again after {wait} seconds."}).encode()
        await send({"type": "http.response.start", "status": 429, "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()), (b"retry-after", str(wait).encode())]})
        await send({"type": "http.response.body", "body": body})
