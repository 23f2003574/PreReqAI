"""Optional bearer-token authentication of the HTTP API.

PreReqAI's server is built for the learner's own computer (see backend/security.py), where anything that can reach it can list, read and delete sessions and profiles. A deployment that must be
reachable by others sets PREREQAI_API_TOKEN: every path under /api/ then needs `Authorization: Bearer <token>`. A request without the header gets 401 (with WWW-Authenticate), a request with a
wrong token or another scheme gets 403, and the token is compared in constant time. Not protected: /health (a liveness probe) and the page itself at / (it holds no data and asks the learner for the
token). The API schema and the interactive documentation (/openapi.json, /docs, /redoc) need the token too while one is configured, because the schema lists every endpoint, parameter and model of the
deployment; PREREQAI_PUBLIC_DOCS=1 opts back into public documentation. With no token set nothing changes, so local use needs no setup; the server then logs a warning when it is asked to listen on a non-loopback address
(`--host 0.0.0.0` or UVICORN_HOST), because that exposes every session unauthenticated. The token is never logged, echoed in a response or placed in an error message."""
from typing import Any
import contextlib
import hashlib
import hmac
import json
import logging
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path

from backend.filelock import locked, replace_file
from backend.private_dir import private_dir

TOKEN_ENV = "PREREQAI_API_TOKEN"
PROTECTED_PREFIX = "/api/"
PUBLIC_DOCS_ENV = "PREREQAI_PUBLIC_DOCS"
DOC_PATHS = ("/openapi.json", "/docs", "/redoc")  # the schema and the two pages FastAPI serves from it (/docs/oauth2-redirect included)


def public_docs():
    """Whether PREREQAI_PUBLIC_DOCS asks for the schema and documentation to stay open while a token is configured (1, true, yes or on). Off by default: an authenticated deployment does not publish its API."""
    return (os.environ.get(PUBLIC_DOCS_ENV) or "").strip().lower() in ("1", "true", "yes", "on")


def protected(path):
    """Whether `path` needs the token when one is configured: everything under /api/, and the schema and documentation unless PREREQAI_PUBLIC_DOCS opens them."""
    if path.startswith(PROTECTED_PREFIX):
        return True
    return not public_docs() and any(path == doc or path.startswith(doc + "/") for doc in DOC_PATHS)
LOOPBACK = {"127.0.0.1", "localhost", "::1", "[::1]"}
_log = logging.getLogger("prereqai.security")

MAX_FAILURES_ENV, WINDOW_ENV = "PREREQAI_AUTH_MAX_FAILURES", "PREREQAI_AUTH_LOCKOUT_SECONDS"
DEFAULT_MAX_FAILURES, DEFAULT_WINDOW, MAX_CLIENTS = 10, 60.0, 1024
DIR_ENV = "PREREQAI_AUTH_DIR"  # where the failure counters shared by the worker processes are kept (default: a per-user prereqai-auth-* folder of the temporary directory)
_failures: dict = {}  # the counters of this process, used only when the shared file cannot be: key -> (failures in the current window, when the window started)
_failures_lock = threading.Lock()
_clock = time.time  # wall-clock seconds: the window must mean the same in every process (replaced in tests)


def _number(name, default, whole=False):
    try:
        value = float((os.environ.get(name) or "").strip())
    except ValueError:
        return default
    return int(value) if whole and value >= 1 else (value if value > 0 and not whole else default)


PROXY_ENV = "PREREQAI_TRUSTED_PROXY"


def _event(name, **fields):
    """A structured event (backend/observability.py) so wrong-token traffic can be counted and alerted on; it never carries the token, the address or the header."""
    from backend.observability import log_event

    log_event(name, **fields)


def client_address(scope):
    """The address wrong tokens are counted against. Normally the connection's peer. Behind one reverse proxy every connection comes from the proxy, so one attacker would lock out every learner: with PREREQAI_TRUSTED_PROXY=1
    the LAST entry of X-Forwarded-For (the one the trusted proxy itself appended, which a client cannot forge) is used instead, falling back to the peer when the header is absent or empty. Leave it unset when the server is reachable directly: the header is then client-written."""
    peer = (scope.get("client") or ("unknown",))[0]
    if (os.environ.get(PROXY_ENV) or "").strip().lower() not in ("1", "true", "yes", "on"):
        return peer
    forwarded = next((value.decode("latin-1") for key, value in scope.get("headers", []) if key.lower() == b"x-forwarded-for"), "")
    last = forwarded.split(",")[-1].strip()
    return last[:64] if last else peer


def misconfiguration():
    """Warnings for throttle settings that are set but unusable (the defaults then apply silently, which would hide a typo from whoever tightened them): a list, empty when all is well."""
    found = list(named_tokens()[1])
    for name, whole, default in ((MAX_FAILURES_ENV, True, DEFAULT_MAX_FAILURES), (WINDOW_ENV, False, DEFAULT_WINDOW)):
        value = (os.environ.get(name) or "").strip()
        if value and _number(name, None, whole) is None:
            found.append(f"{name}={value!r} is not a positive {'whole number' if whole else 'number of seconds'}, so the default {default:g} applies.")
    return found


def _key(client):
    """The key a client address is counted under: a hash, so the shared file never holds an address."""
    return hashlib.sha256(str(client).encode("utf-8", "replace")).hexdigest()[:24]


def _store_file():
    configured = (os.environ.get(DIR_ENV) or "").strip()
    owner = os.getuid() if hasattr(os, "getuid") else os.environ.get("USERNAME", "user")
    folder = private_dir(Path(configured) if configured else Path(tempfile.gettempdir()) / f"prereqai-auth-{owner}")
    return folder / "auth-failures.json"


@contextlib.contextmanager
def _state(window):
    """The failure counters {key: [failures in the window, when it started]} for one read-modify-write, shared by every server worker process on this computer through a small file held under the portable cross-process lock
    of backend/filelock.py (the operating system's where there is one, a lock file naming its owner elsewhere), so concurrent failures are counted exactly once each, whichever worker sees them, on every platform. Records whose
    window has ended are dropped on every use and at most MAX_CLIENTS are kept (the oldest go first). When the shared file cannot be used (an unsafe folder, a lock that cannot be taken) that is logged as an error and the counters of
    this process are used instead (`_failures`). The file holds hashed addresses, never a token."""
    with _failures_lock, contextlib.ExitStack() as stack:
        path = None
        try:
            path = _store_file()
            stack.enter_context(locked(path, timeout=5))
        except OSError as error:
            path = None
            _log.error("the shared authentication-counter file cannot be used (%s): counting wrong tokens in this process only", error)
        if path is None:
            data = _failures
        else:
            try:
                loaded = json.loads(path.read_bytes() or b"{}")
            except (OSError, ValueError):
                loaded = {}
            data = {k: (v[0], v[1]) for k, v in loaded.items() if isinstance(k, str) and isinstance(v, list) and len(v) == 2 and all(isinstance(x, (int, float)) for x in v)} if isinstance(loaded, dict) else {}
        now = _clock()
        for stale in [k for k, (_, started) in data.items() if now - started >= window]:
            del data[stale]
        yield data
        while len(data) > MAX_CLIENTS:
            del data[min(data, key=lambda k: data[k][1])]
        if path is not None:
            temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
            temp.write_bytes(json.dumps({k: list(v) for k, v in data.items()}).encode())
            replace_file(temp, path)


def _state_snapshot():
    """A copy of the counters (for tests and diagnostics): {key: (failures, window start)}."""
    with _state(_number(WINDOW_ENV, DEFAULT_WINDOW)) as data:
        return dict(data)


def retry_after(client):
    """Seconds (at least 1) until `client` may try again when it has failed PREREQAI_AUTH_MAX_FAILURES (default 10) times within PREREQAI_AUTH_LOCKOUT_SECONDS (default 60); 0 when it may try now.
    The counters are shared by every server worker process on this computer (see `_state`), so `--workers N` does not multiply the limit; they hold at most MAX_CLIENTS addresses (expired ones go first, then the oldest)."""
    window, limit = _number(WINDOW_ENV, DEFAULT_WINDOW), _number(MAX_FAILURES_ENV, DEFAULT_MAX_FAILURES, whole=True)
    with _state(window) as data:
        held = data.get(_key(client))
        if held is None:
            return 0
        count, started = held
        return max(1, int(window - (_clock() - started) + 0.999)) if count >= limit else 0


def record_failure(client):
    window = _number(WINDOW_ENV, DEFAULT_WINDOW)
    now = _clock()
    with _state(window) as data:
        held = data.get(_key(client))
        data[_key(client)] = (1, now) if held is None else (held[0] + 1, held[1])


def record_success(client):
    with _state(_number(WINDOW_ENV, DEFAULT_WINDOW)) as data:
        data.pop(_key(client), None)


NEXT_TOKEN_ENV = "PREREQAI_API_TOKEN_NEXT"


def configured_token():
    """The configured token, or None when the variable is unset or blank."""
    return (os.environ.get(TOKEN_ENV) or "").strip() or None


REQUIRE_ENV = "PREREQAI_REQUIRE_AUTH"


def auth_required():
    """Whether PREREQAI_REQUIRE_AUTH asks for a token to be mandatory (1, true, yes or on)."""
    return (os.environ.get(REQUIRE_ENV) or "").strip().lower() in ("1", "true", "yes", "on")


def auth_state():
    """'enabled' (a token is configured), 'misconfigured' (a token is required or was set, but none usable: PREREQAI_REQUIRE_AUTH without a token, or a token that is only whitespace) or 'disabled' (the local default:
    nothing set, nothing required)."""
    if named_tokens()[1] or _registry_state() == "broken":
        return "misconfigured"
    if configured_tokens() or _registry_state() == "on":
        return "enabled"
    blank = any((os.environ.get(name) or "") and not (os.environ.get(name) or "").strip() for name in (TOKEN_ENV, NEXT_TOKEN_ENV))
    return "misconfigured" if auth_required() or blank else "disabled"


NAMED_ENV, MIN_NAMED_TOKEN = "PREREQAI_API_TOKENS", 8


def named_tokens():
    """([(name, token)], [problems]) from PREREQAI_API_TOKENS=name:token,name:token. A problem never contains a token. A configuration with any problem is a misconfiguration: the server then refuses every /api/ request (fail closed)
    instead of serving with the entries it could read. A name is 1-64 letters, digits, - or _; a token is at least MIN_NAMED_TOKEN characters without whitespace or comma; names and tokens are each unique, and no token repeats the
    legacy PREREQAI_API_TOKEN(s). The name ends at the first colon, so a token may contain colons."""
    from backend.principal import NAME

    raw = os.environ.get(NAMED_ENV) or ""
    found: list[Any] = []
    problems = []
    legacy = {value for value in ((os.environ.get(n) or "").strip() for n in (TOKEN_ENV, NEXT_TOKEN_ENV)) if value}
    for number, entry in enumerate((part for part in raw.split(",") if part.strip()), 1):
        name, colon, token = entry.strip().partition(":")
        if not colon or not NAME.fullmatch(name):
            problems.append(f"{NAMED_ENV} entry {number} is not name:token with a name of 1-64 letters, digits, - or _.")
        elif len(token) < MIN_NAMED_TOKEN or re.search(r"\s", token):
            problems.append(f"{NAMED_ENV} entry {number} has a token shorter than {MIN_NAMED_TOKEN} characters or with whitespace.")
        elif any(name == other for other, _ in found):
            problems.append(f"{NAMED_ENV} entry {number} repeats an earlier name.")
        elif any(token == other for _, other in found) or token in legacy:
            problems.append(f"{NAMED_ENV} entry {number} repeats another token.")
        else:
            found.append((name, token))
    if raw.strip() and not found and not problems:
        problems.append(f"{NAMED_ENV} is set but names no token.")
    return found, problems


def principal_of(authorization):
    """The principal id ('' for a legacy token) of a valid Authorization header value; every candidate is compared, so the time does not say which one matched."""
    from backend.principal import principal_id

    _scheme, _, credential = (authorization or "").partition(" ")
    credential, who = credential.strip().encode("utf-8"), ""
    for name, token in named_tokens()[0]:
        if hmac.compare_digest(credential, token.encode("utf-8")):
            who = principal_id(name)
    return who


def configured_tokens():
    """Every token the server accepts: PREREQAI_API_TOKEN and, while a token is being rotated, PREREQAI_API_TOKEN_NEXT (blank ones are ignored). Rotation without downtime: set the new token as _NEXT and restart, move clients to it,
    then make it PREREQAI_API_TOKEN and drop _NEXT. An empty list means authentication is off."""
    return [value for value in ((os.environ.get(name) or "").strip() for name in (TOKEN_ENV, NEXT_TOKEN_ENV)) if value] + [token for _, token in named_tokens()[0]]


def _registry_state():
    from backend import token_registry

    return token_registry.state()


def auth_on():
    """Whether any access token is in force: a legacy or named token in the environment, or a managed token registry with records."""
    return bool(configured_tokens()) or _registry_state() == "on"


def registry_principal(authorization):
    """The principal id of a valid managed token in the Authorization header value, else None."""
    from backend import token_registry
    from backend.principal import principal_id

    scheme, _, credential = (authorization or "").partition(" ")
    name = token_registry.verify(credential.strip()) if scheme.lower() == "bearer" else None
    return None if name is None else principal_id(name)


def verify(authorization):
    """None when the header carries a legacy, named or managed token, else the (status, message) of `check`."""
    refusal = check(authorization, configured_tokens())
    if refusal is not None and refusal[0] == 403 and registry_principal(authorization) is not None:
        return None
    return refusal


def check(authorization, token):
    """None when the Authorization header value carries the token; else (status, message): 401 without a Bearer credential, 403 for a wrong token or another scheme."""
    if not authorization:
        return 401, "This server requires an access token: send Authorization: Bearer <token>."
    scheme, _, credential = authorization.partition(" ")
    if scheme.lower() != "bearer" or not credential.strip():
        return 403, "The credential is not a bearer token."
    accepted = [token] if isinstance(token, str) else list(token)
    matches = [hmac.compare_digest(credential.strip().encode("utf-8"), candidate.encode("utf-8")) for candidate in accepted]  # every candidate is compared, so the time does not say which one was close
    if not any(matches):
        return 403, "The access token is not valid."
    return None


class ApiTokenMiddleware:
    """A pure ASGI middleware: when PREREQAI_API_TOKEN is set, requests under /api/ must present it (the variables are read per request, so it can be set or rotated without rebuilding the app)."""

    def __init__(self, app):
        self.app = app

    @staticmethod
    async def _refuse(send, status, message, wait):
        body = json.dumps({"status": "failure", "stage": "authentication", "detail": message, "hint": f"Try again in {wait} seconds."}).encode()
        await send({"type": "http.response.start", "status": status, "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()), (b"retry-after", str(wait).encode())]})
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope, receive, send):
        token = configured_tokens() or None
        registry = _registry_state() if scope["type"] == "http" else "off"
        if scope["type"] == "http" and (named_tokens()[1] or registry == "broken") and protected(scope["path"]) and scope["method"] != "OPTIONS":  # a broken PREREQAI_API_TOKENS serves nothing, whatever else is configured
            _event("auth_misconfigured", level=logging.ERROR)
            body = json.dumps({"status": "failure", "stage": "authentication", "detail": "This server requires authentication but its access-token configuration is not usable.", "hint": f"Fix {NAMED_ENV} (see the server log)."}).encode()
            return await self._send(send, 503, body)
        if scope["type"] != "http" or not protected(scope["path"]) or scope["method"] == "OPTIONS":
            return await self.app(scope, receive, send)
        if token is None and registry != "on":
            if auth_state() == "misconfigured":  # authentication was asked for (or a token was set) but there is none to check: nothing is served, rather than everything
                _event("auth_misconfigured", level=logging.ERROR)
                body = json.dumps({"status": "failure", "stage": "authentication", "detail": "This server requires authentication but no usable access token is configured.",
                                   "hint": f"Set {TOKEN_ENV} to a non-blank token, or unset {REQUIRE_ENV} (and a blank {TOKEN_ENV}) to run without one."}).encode()
                return await self._send(send, 503, body)
            _warn_exposed_socket(scope)
            return await self.app(scope, receive, send)
        client = client_address(scope)
        wait = retry_after(client)
        if wait:  # too many wrong tokens from this address: refuse without comparing anything
            _log.warning("API token attempts from one client are throttled (%d s left)", wait)
            _event("auth_throttled", level=logging.WARNING, retry_after_seconds=wait)
            return await self._refuse(send, 429, "Too many invalid access tokens from this address; wait before trying again.", wait)
        authorization = next((value.decode("latin-1") for key, value in scope["headers"] if key.lower() == b"authorization"), "")
        refusal = check(authorization, token or [])
        managed = registry_principal(authorization) if refusal is not None and refusal[0] == 403 else None
        if refusal is None or managed is not None:
            record_success(client)
            from backend import principal

            marker = principal.set_current(principal_of(authorization) if managed is None else managed)
            try:
                return await self.app(scope, receive, send)
            finally:
                principal.reset(marker)
        status, message = refusal
        _event("auth_refused", level=logging.WARNING, status=status, credential_sent=bool(authorization))
        if authorization:  # a request that sent no credential at all is not a guess at the token
            record_failure(client)
        body = json.dumps({"status": "failure", "stage": "authentication", "detail": message, "hint": f"Set the {TOKEN_ENV} value of the server as a bearer token."}).encode()
        await self._send(send, status, body, [(b"www-authenticate", b"Bearer")] if status == 401 else [])

    @staticmethod
    async def _send(send, status, body, extra=()):
        await send({"type": "http.response.start", "status": status, "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()), *extra]})
        await send({"type": "http.response.body", "body": body})


_warned_sockets: set = set()


def _warn_exposed_socket(scope):
    """The socket a request really arrived on (the ASGI server's address), once per address: a server started any other way than `--host`/UVICORN_HOST (gunicorn, a config file, a container entry point)
    that listens beyond loopback with no token is still reported."""
    server = scope.get("server")
    host = server[0] if server else None
    if host and host not in _warned_sockets:
        _warned_sockets.add(host)
        message = exposure_warning(host, False)
        if message:
            _log.warning(message)
            _event("auth_exposed_socket", level=logging.WARNING)


def bind_host(argv=None, environ=None):
    """The address the server was asked to listen on (`--host X`, `--host=X`, or UVICORN_HOST), or None when it was not named (uvicorn then listens on 127.0.0.1)."""
    argv, environ = list(sys.argv if argv is None else argv), os.environ if environ is None else environ
    for position, argument in enumerate(argv):
        if argument == "--host" and position + 1 < len(argv):
            return argv[position + 1]
        if argument.startswith("--host="):
            return argument.split("=", 1)[1]
    return environ.get("UVICORN_HOST") or None


def exposure_warning(host, token_set):  # token_set: whether any token is configured
    """A warning text when the server listens beyond this computer without a token, else None."""
    if token_set or not host or host.strip().lower() in LOOPBACK:
        return None
    return (f"PreReqAI is listening on {host} without {TOKEN_ENV}: anyone who can reach this address can list, read and delete sessions and profiles. "
            f"Set {TOKEN_ENV} to require a bearer token, or listen on 127.0.0.1.")


def warn_if_exposed(argv=None, environ=None):
    message = exposure_warning(bind_host(argv, environ), bool(configured_tokens()))
    if message:
        _log.warning(message)
    return message
