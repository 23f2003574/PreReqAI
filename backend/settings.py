"""Every PREREQAI_* setting the product reads, in one place: its type, default, meaning and whether it is secret.

The registry is the source of docs/settings.md (`python -m backend.settings` prints it; a test fails when the file drifts), of the start-up check and of the test that every PREREQAI_* name used in the code is registered. At start-up
`problems()` names a value that is set but unusable (the code then uses the default, which used to be silent) and a PREREQAI_* variable nobody reads (usually a typo, with the nearest registered name). A secret's value is never put in a message."""
import difflib
import os
import sys
from dataclasses import dataclass

TRUE, FALSE = ("1", "true", "yes", "on"), ("0", "false", "no", "off", "")


@dataclass(frozen=True)
class Setting:
    name: str
    kind: str  # bool, int, float, str, path, choice, list
    default: str
    description: str
    area: str
    secret: bool = False
    minimum: float | None = None
    choices: tuple = ()
    internal: bool = False  # for the test suite or an experiment: listed, not advertised


S = Setting
REGISTRY = (
    S("PREREQAI_API_TOKEN", "str", "unset", "Bearer token every /api/ request must present (unset: no authentication, local use).", "authentication", secret=True),
    S("PREREQAI_API_TOKEN_NEXT", "str", "unset", "A second token accepted while the first is being rotated.", "authentication", secret=True),
    S("PREREQAI_API_TOKENS", "list", "unset", "name:token,name:token: one token per learner; each learner's data is kept apart.", "authentication", secret=True),
    S("PREREQAI_TOKEN_REGISTRY", "path", "~/.prereqai/tokens.json", "file of managed learner tokens (salted hashes only; manage with python -m backend.token_registry tokens create|list|revoke|rotate); revocation applies without a restart.", "authentication"),
    S("PREREQAI_REQUIRE_AUTH", "bool", "off (the container image sets 1)", "Refuse every /api/ request when no usable token is configured; also turns the default request budgets on.", "authentication"),
    S("PREREQAI_AUTH_MAX_FAILURES", "int", "10", "Wrong tokens one client may send per lockout window before it is throttled.", "authentication", minimum=1),
    S("PREREQAI_AUTH_LOCKOUT_SECONDS", "float", "60", "Length of the wrong-token window.", "authentication", minimum=0),
    S("PREREQAI_AUTH_DIR", "path", "per-user temp folder", "Where the wrong-token counters shared by worker processes are kept.", "authentication"),
    S("PREREQAI_PUBLIC_DOCS", "bool", "off", "Keep /openapi.json, /docs and /redoc open while a token is configured (off: they need the token too).", "authentication"),
    S("PREREQAI_TRUSTED_PROXY", "bool", "off", "Count clients by the last X-Forwarded-For entry (set it only behind one reverse proxy).", "network"),
    S("PREREQAI_TRUSTED_HOSTS", "list", "loopback names", "Extra Host header names (name or name:port) the server answers to.", "network"),
    S("PREREQAI_CORS_ORIGINS", "list", "none", "Browser origins allowed to call the API.", "network"),
    S("PREREQAI_ALLOW_TESTSERVER", "bool", "off", "Accept the test client's Host header (test suite only).", "network", internal=True),
    S("PREREQAI_RATE_ANALYZE", "int", "off; 10 when authentication is required", "Analyses per window per client (0: unlimited).", "rate limits", minimum=0),
    S("PREREQAI_RATE_QUESTION", "int", "off; 30 when authentication is required", "Tutor questions per window per client (0: unlimited).", "rate limits", minimum=0),
    S("PREREQAI_RATE_IMPORT", "int", "off; 10 when authentication is required", "Profile imports per window per client (0: unlimited).", "rate limits", minimum=0),
    S("PREREQAI_RATE_DIAGNOSTIC", "int", "off; 120 when authentication is required", "Diagnostic questions and answers per window (0: unlimited).", "rate limits", minimum=0),
    S("PREREQAI_RATE_QUIZ_ANSWER", "int", "off; 120 when authentication is required", "Paper-quiz answers per window (0: unlimited).", "rate limits", minimum=0),
    S("PREREQAI_RATE_REVIEW_GRADE", "int", "off; 120 when authentication is required", "Review answers and grades per window (0: unlimited).", "rate limits", minimum=0),
    S("PREREQAI_RATE_PLAN_START", "int", "off; 30 when authentication is required", "Plan starts per window (0: unlimited).", "rate limits", minimum=0),
    S("PREREQAI_RATE_WINDOW_SECONDS", "float", "60", "Length of the request-budget window.", "rate limits", minimum=0),
    S("PREREQAI_RATE_DIR", "path", "per-user temp folder", "Where the request counters shared by worker processes are kept.", "rate limits"),
    S("PREREQAI_SESSION_DIR", "path", "unset (sessions in memory only)", "Folder of saved sessions.", "storage"),
    S("PREREQAI_SESSION_MAX_AGE_DAYS", "float", "30", "Days without activity before a saved session expires (0: never).", "storage", minimum=0),
    S("PREREQAI_MAX_SAVED_SESSIONS", "int", "200", "Saved sessions kept per learner, oldest deleted first (0: unlimited).", "storage", minimum=0),
    S("PREREQAI_PROFILE_DIR", "path", "unset (learner profiles off)", "Folder of learner profiles and custom concepts.", "storage"),
    S("PREREQAI_EXPORT_KEY_DIR", "path", "the profile folder, else ~/.prereqai", "Where the secret key that gives one learner one pseudonym in every attempt-log export is kept (private, never exported).", "storage"),
    S("PREREQAI_CUSTOM_CONCEPTS", "path", "custom_concepts.json in the profile folder", "File of the learner's confirmed custom concepts.", "storage"),
    S("PREREQAI_ANALYSIS_CACHE_DIR", "path", "unset (memory only)", "Folder of cached analyses.", "storage"),
    S("PREREQAI_ANALYSIS_CACHE_MAX_ENTRIES", "int", "built-in limit", "Cached analyses kept on disk.", "storage", minimum=1),
    S("PREREQAI_CACHE_DIR", "path", "per-user cache folder", "Folder of downloaded papers (arXiv and PDF links).", "storage"),
    S("PREREQAI_JOBS_DIR", "path", "per-user temp folder", "Where asynchronous analysis job records are kept, shared by worker processes.", "jobs"),
    S("PREREQAI_SLOTS_DIR", "path", "per-user temp folder", "Where the analysis-slot files shared by worker processes are kept.", "jobs"),
    S("PREREQAI_MAX_CONCURRENT_ANALYSES", "int", "number of CPUs, 1 to 4", "Analyses allowed at once on this computer.", "jobs", minimum=1),
    S("PREREQAI_METRICS_DIR", "path", "per-user temp folder", "Where each worker's metric counters are written for /metrics to merge.", "observability"),
    S("PREREQAI_PORTABLE_LOCKS", "bool", "off", "Use lock files instead of the operating system's file locks.", "jobs"),
    S("PREREQAI_MAX_ANALYSIS_SECONDS", "float", "unset", "Time limit of one analysis.", "analysis", minimum=0),
    S("PREREQAI_MAX_PDF_PAGES", "int", "1000", "Longest PDF accepted, in pages.", "analysis", minimum=1),
    S("PREREQAI_MAX_PAGE_PIXELS", "int", "200000000", "Largest page, in pixels, that is rendered.", "analysis", minimum=1),
    S("PREREQAI_MAX_WORKER_OUTPUT_MB", "int", "256", "Largest result the PDF worker may return.", "analysis", minimum=1),
    S("PREREQAI_PARSE_MEMORY_MB", "int", "2048", "Memory limit of the PDF worker.", "analysis", minimum=0),
    S("PREREQAI_PARSE_SECONDS", "float", "600", "Time limit of the PDF page check.", "analysis", minimum=0),
    S("PREREQAI_WORKER_SECONDS", "float", "600", "Time limit of the PDF worker.", "analysis", minimum=0),
    S("PREREQAI_PARSE_INPROCESS", "bool", "off", "Read PDFs in the server process instead of the isolated worker (test suite only).", "analysis", internal=True),
    S("PREREQAI_TABLE_WORKERS", "int", "up to 4", "Processes for table extraction (1: off).", "analysis", minimum=1),
    S("PREREQAI_OCR_LANGS", "str", "eng", "Tesseract languages for scanned pages.", "analysis"),
    S("PREREQAI_PDF_URL_MAX_MB", "float", "50", "Largest PDF downloaded from a link.", "ingestion", minimum=0),
    S("PREREQAI_PDF_URL_TIMEOUT_SECONDS", "float", "30", "Time limit of a PDF download.", "ingestion", minimum=0),
    S("PREREQAI_ALLOW_HTTP_PDF_URLS", "bool", "off", "Allow plain http links (https only by default).", "ingestion"),
    S("PREREQAI_RETRIEVAL", "choice", "hybrid", "Passage search: hybrid, or lexical only.", "tutor", choices=("hybrid", "lexical")),
    S("PREREQAI_TUTOR_PROVIDER", "choice", "built-in", "Tutor: the built-in one, or gemini (needs GEMINI_API_KEY and google-genai).", "tutor", choices=("", "builtin", "built-in", "gemini")),
    S("PREREQAI_GEMINI_MODEL", "str", "gemini-2.5-flash", "Gemini model used when the tutor provider is gemini.", "tutor"),
    S("PREREQAI_TUTOR_MAX_OUTPUT_TOKENS", "int", "built-in limit", "Longest tutor answer requested from the provider.", "tutor", minimum=1),
    S("PREREQAI_TUTOR_TIMEOUT_SECONDS", "float", "built-in limit", "Time limit of one provider call.", "tutor", minimum=0),
    S("PREREQAI_VALIDATE_RESPONSES", "bool", "off", "Check every modelled 200 JSON response against its documented model and answer 500 (stage response_validation, field locations only, never values) on a mismatch; for tests, CI and staging.", "api"),
    S("PREREQAI_ENABLE_RECOVERY_API", "bool", "off", "Mount the agent-task recovery-decision API (imports about 260 more modules).", "api"),
)
BY_NAME = {s.name: s for s in REGISTRY}


def _bad(setting, value):
    """Why a set value is unusable, or None. Never repeats a secret."""
    text = value.strip()
    if text == "":
        return None
    kind = setting.kind
    try:
        if kind == "bool":
            return None if text.lower() in TRUE + FALSE else "is not a yes/no value (use 1, true, yes, on, 0, false, no or off)"
        if kind in ("int", "float"):
            number = float(text)
            if kind == "int" and number != int(number):
                return "is not a whole number"
            if setting.minimum is not None and number < setting.minimum:
                return f"is below the minimum of {setting.minimum:g}"
        if kind == "choice" and text.lower() not in setting.choices:
            return "is not one of " + ", ".join(c for c in setting.choices if c)
    except ValueError:
        return "is not a number"
    return None


def problems(environ=None):
    """[message]: each set PREREQAI_* variable that is unusable (the default then applies) or that nothing reads, with the nearest registered name. A message never contains a secret's value."""
    environ = os.environ if environ is None else environ
    found = []
    for name in sorted(environ):
        if not name.startswith("PREREQAI_"):
            continue
        setting = BY_NAME.get(name)
        if setting is None:
            near = difflib.get_close_matches(name, [n for n in BY_NAME if not BY_NAME[n].internal], n=1, cutoff=0.8)
            found.append(f"{name} is not a PreReqAI setting, so it has no effect" + (f"; did you mean {near[0]}?" if near else "") + ".")
            continue
        why = _bad(setting, environ[name])
        if why:
            shown = "its value" if setting.secret else repr(environ[name])
            found.append(f"{name}={shown} {why}, so the default ({setting.default}) applies.")
    return found


def render_markdown():
    lines = ["# Settings", "", "Generated from `backend/settings.py` (`python -m backend.settings`); a test fails when this file differs. Every setting is an environment variable.", ""]
    for area in dict.fromkeys(s.area for s in REGISTRY):
        lines += [f"## {area.capitalize()}", "", "| Variable | Type | Default | Meaning |", "|---|---|---|---|"]
        for s in (x for x in REGISTRY if x.area == area):
            note = " **Secret.**" if s.secret else " For tests only." if s.internal else ""
            lines.append(f"| `{s.name}` | {s.kind} | {s.default} | {s.description}{note} |")
        lines.append("")
    return "\n".join(lines)


def log_startup(environ=None):
    """Logs each problem once at start-up (the server's lifespan calls this)."""
    import logging

    for message in problems(environ):
        logging.getLogger("prereqai.settings").warning(message)


if __name__ == "__main__":
    sys.stdout.write(render_markdown() + "\n")
