from backend.python_version import check_python_version

check_python_version()  # before the imports below, which fail obscurely on an old interpreter

import logging
from contextlib import asynccontextmanager
import os

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.api.workflow_result import (
    failure_response,
)

from backend.api.prerequisite_routes import (
    router as prerequisite_router,
)

from backend.api.session_routes import (
    router as session_router,
)

from backend.api.curriculum_routes import (
    router as curriculum_router,
)

from backend.api.profile_routes import (
    router as profile_router,
)

from backend.api.review_routes import (
    router as review_router,
)

from backend.api.custom_concept_routes import router as custom_concept_router
from backend.api.account_routes import router as account_router
from backend.api.web_routes import (
    router as web_router,
)

from backend.version import __version__
from backend.platform import (  # noqa: F401  (kept as backend.main.platform)
    platform,
)

# The HTTP server writes failed-analysis log lines (see PreReqAIPlatform._log_unsuccessful) to stderr; the CLI does not.
_analysis_log = logging.getLogger("prereqai.analysis")
if not any(isinstance(h, logging.StreamHandler) for h in _analysis_log.handlers):
    _analysis_log.addHandler(logging.StreamHandler())

@asynccontextmanager
async def _lifespan(_app):
    from backend.api_auth import warn_if_exposed

    from backend import settings

    settings.log_startup()  # a mistyped or unusable PREREQAI_* variable is named in the log
    warn_if_exposed()  # a warning when the server listens beyond this computer with no PREREQAI_API_TOKEN
    yield


app = FastAPI(
    title="PreReqAI",
    version=__version__,
    lifespan=_lifespan,
)

def cors_origins() -> list[str]:
    """Origins allowed to call the API from a browser: PREREQAI_CORS_ORIGINS, comma separated (unset or blank: none)."""
    return [origin.strip().rstrip("/") for origin in os.environ.get("PREREQAI_CORS_ORIGINS", "").split(",") if origin.strip()]


from backend.security import LocalSecurityMiddleware  # noqa: E402

from backend.api_auth import ApiTokenMiddleware  # noqa: E402
from backend.observability import EVENT_LOGGER, RequestIdMiddleware  # noqa: E402

_events_log = logging.getLogger(EVENT_LOGGER)
if not any(isinstance(h, logging.StreamHandler) for h in _events_log.handlers):
    _events_log.addHandler(logging.StreamHandler())  # one JSON line per event on stderr; PREREQAI_LOG_LEVEL-style control is the logging configuration's job
    _events_log.setLevel(logging.INFO)

from backend.rate_limit import RateLimitMiddleware  # noqa: E402

from backend.api.response_validation import ResponseValidationMiddleware  # noqa: E402

app.add_middleware(ResponseValidationMiddleware)  # innermost: PREREQAI_VALIDATE_RESPONSES=1 checks modelled 200 bodies against their models (off by default; backend/api/response_validation.py)
app.add_middleware(RateLimitMiddleware)  # behind the token check: a request with a wrong token is refused before it is counted (see backend/rate_limit.py)
app.add_middleware(ApiTokenMiddleware)  # PREREQAI_API_TOKEN: bearer token for /api/ (off when unset; see backend/api_auth.py)
app.add_middleware(RequestIdMiddleware)  # outermost but one: every refusal, including a security or token refusal, carries a request id and is logged
app.add_middleware(LocalSecurityMiddleware)  # added last, so it runs first: Host, Origin and content-type checks and the security headers (see backend/security.py)

app.include_router(
    prerequisite_router,
)

app.include_router(
    session_router,
)

app.include_router(
    profile_router,
)

app.include_router(
    review_router,
)

app.include_router(
    curriculum_router,
)

RECOVERY_ENV = "PREREQAI_ENABLE_RECOVERY_API"


def recovery_api_enabled() -> bool:
    """Whether PREREQAI_ENABLE_RECOVERY_API asks for the recovery-decision API (1, true, yes or on). It belongs to the agent-task recovery subsystem, not to the learning workflow, and importing it loads hundreds of modules, so it is
    off unless asked for; the `recovery-decision` command-line commands do not need it."""
    return os.environ.get(RECOVERY_ENV, "").strip().lower() in ("1", "true", "yes", "on")


if recovery_api_enabled():
    from backend.api.recovery_decision_routes import router as recovery_decision_router  # imported only now: the module's own services load the agent_* packages

    app.include_router(recovery_decision_router)

app.include_router(
    custom_concept_router,
)

app.include_router(account_router)

app.include_router(
    web_router,
)


def route_methods(application: FastAPI) -> list[str]:
    """Every HTTP method some route of `application` answers (HEAD and OPTIONS aside), sorted: the single source of the methods a cross-origin page may use.
    A hand-written list fell behind the routes once (PUT /api/profiles/{name}/consent was refused at preflight), so the list is read from the routes themselves."""
    def walk(routes) -> set[str]:
        found: set[str] = set()
        for route in routes:
            if getattr(route, "methods", None):
                found |= set(route.methods)
            elif hasattr(route, "original_router"):  # FastAPI 0.16x keeps an included router as one entry that points at the router it includes
                found |= walk(route.original_router.routes)
            elif hasattr(route, "routes"):  # a mount or an older, flattened include
                found |= walk(route.routes)
        return found

    return sorted(walk(application.routes) - {"HEAD", "OPTIONS"})


if cors_origins():  # off by default: a same-origin or command-line deployment needs no cross-origin access
    from starlette.middleware import Middleware

    # appended, not added: the middleware list runs outermost first, and CORS stays the innermost layer it always was. It is installed after every router is included, so the methods cover them all.
    app.user_middleware.append(Middleware(CORSMiddleware, allow_origins=cors_origins(), allow_methods=route_methods(app), allow_headers=["*"]))


def _is_operator(request: Request) -> bool:
    """Whether the caller may see the server's configuration: always where no token is configured and none is required (local use), else only with a valid token. A broken token configuration shows nothing to anyone."""
    from backend import api_auth

    if api_auth.named_tokens()[1] or (not api_auth.auth_on() and api_auth.auth_state() == "misconfigured"):
        return False
    return not api_auth.auth_on() or api_auth.verify(request.headers.get("authorization", "")) is None


@app.get("/health", tags=["Service"])
def health(request: Request):
    """Liveness probe for deployments and uptime checks: the server is up, which release it is, and how many of its analysis slots (see backend/analysis_slots.py, shared by every worker on this computer) are in use,
    so an operator can see saturation before clients start getting 503. `warnings` appears only when a limit or throttle setting is set to something unusable and its default is being used instead."""
    from backend import analysis_slots

    try:
        analysis = {"limit": analysis_slots.limit(), "active": analysis_slots.active()}
    except OSError:  # the slot folder is unusable: the server is still up
        analysis = {"limit": analysis_slots.limit(), "active": None}
    from backend import api_auth

    from backend import rate_limit

    if not _is_operator(request):  # an anonymous probe learns only that the server is up and which release it is: not its authentication setting, its load or the names of its settings
        return {"status": "ok", "service": "PreReqAI", "version": __version__}
    from backend import settings

    warnings = [message for message in (analysis_slots.misconfiguration(), *api_auth.misconfiguration(), *rate_limit.misconfiguration()) if message]
    warnings += [p for p in settings.problems() if not any(p.split("=")[0].split()[0] in w for w in warnings)]  # a setting its own module already reports is not listed twice
    return {"status": "ok", "service": "PreReqAI", "version": __version__, "auth": api_auth.auth_state(), "analysis": analysis, **({"warnings": warnings} if warnings else {})}


@app.get("/ready", tags=["Service"])
def ready(request: Request):
    """Readiness probe: 200 when the server can take work (writable slot and job folders, the PDF library, a usable authentication setting), else 503. /health says the process is up; this says it can serve. With a token configured a caller
    without a valid one gets the status only: the failing checks and the authentication setting are for the operator."""
    from fastapi.responses import JSONResponse

    from backend import api_auth, metrics

    is_ready, body = metrics.readiness()
    if (api_auth.auth_on() or api_auth.auth_state() == "misconfigured") and (not api_auth.auth_on() or api_auth.verify(request.headers.get("authorization", ""))):
        body = {"status": body["status"]}
    return JSONResponse(body, status_code=200 if is_ready else 503)


@app.get("/metrics", tags=["Service"], include_in_schema=False)
def metrics_text(request: Request):
    """Prometheus text-format metrics (see backend/metrics.py). With a token configured it needs the same bearer token as the API; the series carry no learner, paper, session or address."""
    from fastapi.responses import PlainTextResponse

    from backend import api_auth, metrics

    if api_auth.auth_on():
        refusal = api_auth.verify(request.headers.get("authorization", ""))
        if refusal:
            return PlainTextResponse(refusal[1], status_code=refusal[0], headers={"WWW-Authenticate": "Bearer"} if refusal[0] == 401 else {})
    return PlainTextResponse(metrics.render(), media_type="text/plain; version=0.0.4; charset=utf-8")


def _field(location) -> str:
    """("body", "mode") -> "mode": the request field a client actually sent."""
    parts = [str(part) for part in location if part not in ("body", "query", "path")]
    return ".".join(parts) or "request body"


def _problem(error) -> str:
    """One validation error as text. A body that is not valid JSON locates the error by character position, which `_field` would
    print as a bare number ("1: JSON decode error"): name the body and say what the number is."""
    if error.get("type") == "json_invalid":
        position = error["loc"][-1] if error["loc"] and isinstance(error["loc"][-1], int) else None
        return f"request body: {error['msg']}" + (f" (at character {position})" if position is not None else "")
    return f"{_field(error['loc'])}: {error['msg']}"


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    """An unknown path (404) or a wrong method (405) gets the failure envelope too, so a caller can always read
    `status`, `detail` and `hint` instead of FastAPI's bare {"detail": ...}. `detail` and the headers (Allow) are unchanged."""
    response = failure_response(
        exc.status_code, "routing", str(exc.detail),
        hint="Check the path and HTTP method; see /docs for the endpoints this service offers.",
    )
    response.headers.update(exc.headers or {})
    return response


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    """An error no route anticipated (a bug, a failed rebuild) gets the failure envelope too, naming the underlying error,
    instead of the server's bare plain-text "Internal Server Error" that a client cannot read `status` from."""
    request_id = request.scope.get("prereqai_request_id") or "unavailable"
    logging.getLogger(__name__).error("Unhandled error on %s %s (request %s)", request.method, request.url.path, request_id, exc_info=exc)  # the cause is for the operator's log
    response = failure_response(
        500, "server", "The request failed unexpectedly",
        hint=f"Retry the request; if it keeps failing, report request id {request_id} to the operator.",
    )
    if request_id != "unavailable":
        response.headers["X-Request-ID"] = request_id
    return response


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    """A malformed request (missing upload, unknown tutor mode, missing
    question...) gets the same failure envelope as every other PreReqAI
    failure -- naming each bad field and what it should be -- instead of
    FastAPI's raw validation list. The status code stays 422."""
    problems = [_problem(error) for error in exc.errors()]
    return failure_response(
        422, "input", "Invalid request: " + "; ".join(problems),
        hint="Fix the fields named above; see /docs for each endpoint's expected request.",
    )


# The routers declare 404 "Unknown session" for every route they hold, but a route with no session in its path can never answer
# it: analysing a paper creates the session, and listing sessions finds none "unknown". Keep /openapi.json (what generated
# clients are built from) to the responses the service can really send.
_NO_SESSION_ROUTES = (("/api/prerequisites/analyze", "post"), ("/api/session", "get"))


_default_openapi = app.openapi


def _openapi_schema():
    first_build = app.openapi_schema is None
    schema = _default_openapi()
    if first_build:  # FastAPI caches the schema it returns, so it is trimmed once
        for path, method in _NO_SESSION_ROUTES:
            schema["paths"][path][method]["responses"].pop("404", None)
        from backend.api.schemas import SUCCESS_MODELS

        components = schema.setdefault("components", {}).setdefault("schemas", {})
        for (method, path), model in SUCCESS_MODELS.items():  # documentation only: the typed success body of each endpoint (backend/api/schemas.py)
            body = model.model_json_schema(ref_template="#/components/schemas/{model}")
            components.update(body.pop("$defs", {}))
            components[model.__name__] = body
            schema["paths"][path][method]["responses"]["200"]["content"] = {"application/json": {"schema": {"$ref": f"#/components/schemas/{model.__name__}"}}}
        for item in schema["paths"].values():  # a malformed request is answered with the failure envelope (invalid_request below), never FastAPI's validation list
            for operation in item.values():
                response = operation.get("responses", {}).get("422") if isinstance(operation, dict) else None
                if response and "HTTPValidationError" in str(response):
                    response["description"] = "Invalid request"
                    response["content"] = {"application/json": {"schema": {"$ref": "#/components/schemas/FailureEnvelope"}}}
        components.pop("HTTPValidationError", None), components.pop("ValidationError", None)
    return schema


app.openapi = _openapi_schema  # type: ignore[method-assign]  # FastAPI's documented way to customise the schema
