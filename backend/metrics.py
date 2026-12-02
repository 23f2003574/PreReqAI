"""Prometheus text-format metrics and the readiness checks of the server.

Metrics are fed by the structured events the server already emits (backend/observability.py `log_event` calls `observe`), so every counter is tied to something that really happened, and read at scrape time for the
values that live elsewhere (analysis slots, job records). Every label value comes from a closed list below (`_label`): a route is the route TEMPLATE (or "unmatched"), a status is its class (2xx...), an error category is one of
the server's own categories, and anything else becomes "other", so what a client sends can never create a new series, and no learner, paper, session, token or address is ever a label. Counters are per server process (as is usual
for Prometheus: scrape every worker, or sum them); the slot and job gauges are read from the state every worker shares. Recording never raises and never waits on I/O: a failed observation is dropped, not allowed to fail a request.
The histograms use fixed buckets. `readiness` checks what the server needs to take work (a writable slot folder and job folder, the PDF library, a usable authentication setting)."""
import tempfile
import threading
from importlib import import_module

from backend.version import __version__

BUCKETS = (0.01, 0.05, 0.1, 0.5, 1.0, 5.0, 30.0, 120.0)
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")
ERROR_CATEGORIES = ("timeout", "input_limit", "resource_limit", "worker_failure", "invalid_input", "cancelled", "dependency", "internal", "none")
ROUTE_CLASSES = ("analyze", "question", "import", "diagnostic", "quiz_answer", "review_grade", "plan_start")
_lock = threading.Lock()
_counters = {}  # (metric, ((label, value), ...)) -> number
_histograms = {}  # metric -> [bucket counts..., +Inf count, sum]


def _label(value, allowed, default="other"):
    return value if value in allowed else default


def _inc(metric, labels=(), amount=1):
    key = (metric, tuple(labels))
    _counters[key] = _counters.get(key, 0) + amount


def _histogram(metric, seconds):
    row = _histograms.setdefault(metric, [0] * (len(BUCKETS) + 1) + [0.0])
    for index, bound in enumerate(BUCKETS):
        if seconds <= bound:
            row[index] += 1
    row[len(BUCKETS)] += 1
    row[-1] += seconds


def reset():
    with _lock:
        _counters.clear()
        _histograms.clear()


def observe(event, fields):
    """Counts one structured event. Never raises."""
    try:
        with _lock:
            if event == "request":
                seconds = float(fields.get("duration_ms") or 0) / 1000  # parsed first: an event that cannot be read is dropped whole, never half counted
                status = fields.get("status")
                route = fields.get("route")
                route = route if isinstance(route, str) and (route.startswith("/") and len(route) <= 120) else "unmatched"
                _inc("prereqai_http_requests_total", (("method", _label(fields.get("method"), METHODS)), ("route", route), ("status_class", f"{status // 100}xx" if isinstance(status, int) and 100 <= status < 600 else "other")))
                _histogram("prereqai_http_request_duration_seconds", seconds)
            elif event == "analysis":
                seconds = float(fields.get("duration_ms") or 0) / 1000
                outcome = "success" if fields.get("status") == "success" else "failed"
                _inc("prereqai_analyses_total", (("outcome", outcome), ("error_category", _label(fields.get("error_category") or "none", ERROR_CATEGORIES))))
                _histogram("prereqai_analysis_duration_seconds", seconds)
            elif event in ("auth_refused", "auth_throttled", "auth_misconfigured"):
                _inc("prereqai_auth_refusals_total", (("reason", event[5:]),))
            elif event == "rate_limited":
                _inc("prereqai_rate_limited_total", (("route_class", _label(fields.get("route_class"), ROUTE_CLASSES)),))
            elif event == "overloaded":
                _inc("prereqai_analysis_overloaded_total")
            elif event == "cache":
                _inc("prereqai_analysis_cache_events_total", (("result", _label(fields.get("result"), ("hit", "miss", "stored", "not_stored_partial"))),))
            elif event in ("worker_start", "worker_end", "worker_failed", "worker_refused"):
                _inc("prereqai_pdf_worker_events_total", (("event", event[7:]),))
    except Exception:  # a metric is never worth a failed request
        pass


def _escape(value):
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _line(metric, labels, value):
    inner = ",".join(f'{name}="{_escape(text)}"' for name, text in labels)
    return f"{metric}{{{inner}}} {value}" if inner else f"{metric} {value}"


HELP = {
    "prereqai_http_requests_total": "HTTP requests by method, route template and status class",
    "prereqai_http_request_duration_seconds": "HTTP request duration",
    "prereqai_analyses_total": "Finished analyses by outcome and error category",
    "prereqai_analysis_duration_seconds": "Analysis duration",
    "prereqai_auth_refusals_total": "Requests refused by authentication: wrong or missing credential, throttled, or required but unconfigured",
    "prereqai_rate_limited_total": "Requests refused with 429 by the request budgets",
    "prereqai_analysis_overloaded_total": "Analyses refused with 503 because every slot was taken",
    "prereqai_analysis_cache_events_total": "Analysis cache events",
    "prereqai_pdf_worker_events_total": "PDF worker lifecycle events",
}


def gauges():
    """[(metric, help, labels, value)] read from the state every worker shares: analysis slots and job records. A source that cannot be read is left out, never faked."""
    found = [("prereqai_build_info", "The release this server runs (always 1)", (("version", __version__),), 1)]
    try:
        from backend import analysis_slots

        limit, active = analysis_slots.limit(), analysis_slots.active()
        found += [("prereqai_analysis_slots_limit", "Analyses allowed at once", (), limit), ("prereqai_analysis_slots_active", "Analyses running now, in every worker", (), active),
                  ("prereqai_analysis_slot_saturation", "Share of the analysis slots in use", (), round(active / limit, 4) if limit else 0)]
    except OSError:
        pass
    try:
        from backend import analysis_jobs

        counts = analysis_jobs.jobs.counts()
        found += [("prereqai_analysis_jobs", "Asynchronous analysis jobs by state, in every worker", (("state", state),), counts.get(state, 0)) for state in (analysis_jobs.QUEUED, analysis_jobs.RUNNING, *analysis_jobs.FINISHED)]
    except OSError:
        pass
    return found


def render():
    """The metrics in Prometheus text exposition format."""
    with _lock:
        counters, histograms = dict(_counters), {name: list(row) for name, row in _histograms.items()}
    lines, seen = [], set()
    for (metric, labels), value in sorted(counters.items()):
        if metric not in seen:
            seen.add(metric)
            lines += [f"# HELP {metric} {HELP.get(metric, metric)}", f"# TYPE {metric} counter"]
        lines.append(_line(metric, labels, value))
    for metric, row in sorted(histograms.items()):
        lines += [f"# HELP {metric} {HELP.get(metric, metric)}", f"# TYPE {metric} histogram"]
        lines += [_line(f"{metric}_bucket", (("le", f"{bound:g}"),), row[index]) for index, bound in enumerate(BUCKETS)]
        lines += [_line(f"{metric}_bucket", (("le", "+Inf"),), row[len(BUCKETS)]), _line(f"{metric}_sum", (), round(row[-1], 6)), _line(f"{metric}_count", (), row[len(BUCKETS)])]
    for metric, help_text, labels, value in gauges():
        if metric not in seen:
            seen.add(metric)
            lines += [f"# HELP {metric} {help_text}", f"# TYPE {metric} gauge"]
        lines.append(_line(metric, labels, value))
    return "\n".join(lines) + "\n"


def _writable(folder_function):
    try:
        folder = folder_function()
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".ready-"):
            pass
        return "ok"
    except OSError:
        return "fail: the folder cannot be created or written"


def readiness():
    """(ready, {"status", "checks", "auth"}): what the server needs to take work. A check says only ok or why not, never a path."""
    from backend import analysis_jobs, analysis_slots, api_auth

    checks = {"slot_directory": _writable(analysis_slots._directory), "job_directory": _writable(analysis_jobs._directory)}
    try:
        import_module("pymupdf")
        checks["pdf_library"] = "ok"
    except ImportError:
        checks["pdf_library"] = "fail: PyMuPDF cannot be imported"
    auth = api_auth.auth_state()
    checks["authentication"] = "fail: authentication is required or a token was set, but no usable token is configured" if auth == "misconfigured" else "ok"
    ready = all(value == "ok" for value in checks.values())
    return ready, {"status": "ready" if ready else "not_ready", "checks": checks, "auth": auth}
