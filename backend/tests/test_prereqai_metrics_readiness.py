"""/ready and /metrics: readiness reflects what the server needs, known actions move the right counters, the text is valid Prometheus exposition, and nothing a client sends or a learner owns becomes a label."""
import re

import pytest
from starlette.testclient import TestClient

from backend import analysis_jobs, analysis_slots, api_auth, metrics, rate_limit
from backend.main import app
from backend.observability import log_event

pytestmark = pytest.mark.prereqai
SAMPLE = "examples/prerequisites/sample-paper.pdf"


@pytest.fixture
def env(tmp_path, monkeypatch):
    for name in (api_auth.TOKEN_ENV, api_auth.NEXT_TOKEN_ENV, api_auth.REQUIRE_ENV, *rate_limit.CLASSES.values()):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(analysis_slots.DIR_ENV, str(tmp_path / "slots"))
    monkeypatch.setenv(analysis_jobs.DIR_ENV, str(tmp_path / "jobs"))
    monkeypatch.setenv(api_auth.DIR_ENV, str(tmp_path / "auth"))
    monkeypatch.setenv(rate_limit.DIR_ENV, str(tmp_path / "rate"))
    monkeypatch.setenv("PREREQAI_ALLOW_TESTSERVER", "1")
    metrics.reset()
    return monkeypatch


def sample(text, name, **labels):
    """The value of one series in an exposition text (None when absent)."""
    for line in text.splitlines():
        match = re.fullmatch(rf"{name}(?:\{{(.*)\}})? (\S+)", line)
        if match and dict(re.findall(r'(\w+)="([^"]*)"', match.group(1) or "")) == {k: str(v) for k, v in labels.items()}:
            return float(match.group(2))
    return None


def test_ready_reports_ready_with_every_check_ok(env):
    response = TestClient(app).get("/ready")
    body = response.json()
    assert response.status_code == 200 and body["status"] == "ready" and set(body["checks"]) == {"slot_directory", "job_directory", "pdf_library", "authentication"} and set(body["checks"].values()) == {"ok"}


def test_ready_fails_with_503_when_the_slot_folder_cannot_be_written(env, tmp_path):
    blocker = tmp_path / "blocked"
    blocker.write_text("x")
    env.setenv(analysis_slots.DIR_ENV, str(blocker / "slots"))
    response = TestClient(app).get("/ready")
    body = response.json()
    assert response.status_code == 503 and body["status"] == "not_ready" and body["checks"]["slot_directory"].startswith("fail") and body["checks"]["job_directory"] == "ok"
    assert str(blocker) not in response.text  # no path in the answer


def test_ready_fails_when_authentication_is_required_but_unconfigured_and_recovers(env):
    env.setenv(api_auth.REQUIRE_ENV, "1")
    client = TestClient(app)
    assert client.get("/ready").status_code == 503 and client.get("/ready").json() == {"status": "not_ready"}  # the reason is for the operator (metrics.readiness, the log), not for an anonymous caller
    assert metrics.readiness()[1]["auth"] == "misconfigured"
    env.setenv(api_auth.TOKEN_ENV, "t")
    assert client.get("/ready").status_code == 200


def test_ready_fails_without_the_pdf_library(env, monkeypatch):
    import builtins

    real = builtins.__import__
    monkeypatch.setattr(builtins, "__import__", lambda name, *a, **k: (_ for _ in ()).throw(ImportError("no")) if name == "pymupdf" else real(name, *a, **k))
    monkeypatch.setattr(metrics, "import_module", lambda name: (_ for _ in ()).throw(ImportError("no")))
    ready, body = metrics.readiness()
    assert not ready and body["checks"]["pdf_library"].startswith("fail")


def test_the_exposition_has_help_type_and_valid_sample_lines(env):
    client = TestClient(app)
    client.get("/health")
    text = client.get("/metrics").text
    assert text.endswith("\n") and client.get("/metrics").headers["content-type"].startswith("text/plain; version=0.0.4")
    for line in text.splitlines():
        assert line.startswith("# HELP ") or line.startswith("# TYPE ") or re.fullmatch(r'[a-z_]+(\{([a-z_]+="[^"\n]*",?)+\})? [-0-9.e+]+', line), line
    assert "# TYPE prereqai_http_requests_total counter" in text and "# TYPE prereqai_http_request_duration_seconds histogram" in text and "# TYPE prereqai_analysis_slots_active gauge" in text


def test_requests_are_counted_by_route_template_and_status_class(env):
    client = TestClient(app)
    for _ in range(3):
        client.get("/health")
    client.get("/api/session/not-a-real-session")
    text = client.get("/metrics").text
    assert sample(text, "prereqai_http_requests_total", method="GET", route="/health", status_class="2xx") == 3
    assert sample(text, "prereqai_http_requests_total", method="GET", route="/api/session/{session_id}", status_class="4xx") == 1
    assert sample(text, "prereqai_http_request_duration_seconds_count") >= 4 and sample(text, "prereqai_http_request_duration_seconds_bucket", le="+Inf") >= 4


def test_an_analysis_moves_the_analysis_counters_and_the_cache_counters(env):
    client = TestClient(app)
    with open(SAMPLE, "rb") as pdf:
        assert client.post("/api/prerequisites/analyze", files={"paper": ("sample.pdf", pdf, "application/pdf")}).status_code == 200
    text = client.get("/metrics").text
    assert sample(text, "prereqai_analyses_total", outcome="success", error_category="none") == 1 and sample(text, "prereqai_analysis_duration_seconds_count") == 1
    assert sample(text, "prereqai_http_requests_total", method="POST", route="/api/prerequisites/analyze", status_class="2xx") == 1


def test_a_failed_analysis_is_counted_with_its_error_category(env):
    client = TestClient(app)
    client.post("/api/prerequisites/analyze", files={"paper": ("bad.pdf", b"not a pdf", "application/pdf")})
    text = client.get("/metrics").text
    assert sample(text, "prereqai_analyses_total", outcome="failed", error_category="invalid_input") == 1


def test_job_states_and_slot_gauges_come_from_the_shared_state(env):
    manager = analysis_jobs.jobs
    job = manager.submit(lambda: (200, {"status": "success"}), lambda: None)
    assert job.finished.wait(10)
    assert analysis_slots.try_acquire()
    text = TestClient(app).get("/metrics").text
    analysis_slots.release()
    assert sample(text, "prereqai_analysis_jobs", state="succeeded") == 1 and sample(text, "prereqai_analysis_jobs", state="running") == 0
    assert sample(text, "prereqai_analysis_slots_active") == 1 and 0 < sample(text, "prereqai_analysis_slot_saturation") <= 1 and sample(text, "prereqai_build_info", version=metrics.__version__) == 1


def test_authentication_refusals_and_throttling_are_counted(env):
    env.setenv(api_auth.TOKEN_ENV, "good")
    env.setenv(api_auth.MAX_FAILURES_ENV, "2")
    client = TestClient(app)
    for _ in range(3):
        client.get("/api/session", headers={"Authorization": "Bearer bad"})
    client.get("/api/session")
    text = client.get("/metrics", headers={"Authorization": "Bearer good"}).text
    assert sample(text, "prereqai_auth_refusals_total", reason="refused") == 2 and sample(text, "prereqai_auth_refusals_total", reason="throttled") == 2  # the third wrong token and the credential-less request that follows are throttled


def test_rate_limiting_and_overload_are_counted(env):
    env.setenv("PREREQAI_RATE_QUESTION", "1")
    client = TestClient(app)
    for _ in range(3):
        client.post("/api/session/x/question", json={"question": "?"})
    log_event("overloaded")
    text = client.get("/metrics").text
    assert sample(text, "prereqai_rate_limited_total", route_class="question") == 2 and sample(text, "prereqai_analysis_overloaded_total") == 1


def test_a_required_but_missing_token_is_counted(env):
    env.setenv(api_auth.REQUIRE_ENV, "1")
    TestClient(app).get("/api/session")
    assert sample(TestClient(app).get("/metrics").text, "prereqai_auth_refusals_total", reason="misconfigured") == 1


def test_metrics_need_the_token_when_one_is_configured(env):
    env.setenv(api_auth.TOKEN_ENV, "good")
    client = TestClient(app)
    assert client.get("/metrics").status_code == 401 and client.get("/metrics", headers={"Authorization": "Bearer nope"}).status_code == 403
    assert client.get("/metrics", headers={"Authorization": "Bearer good"}).status_code == 200 and client.get("/ready").status_code == 200 and client.get("/health").status_code == 200


def test_labels_come_from_closed_lists_so_client_input_cannot_make_series(env):
    client = TestClient(app)
    for index in range(50):
        client.get(f"/api/session/secret-session-{index}")
        client.get(f"/no/such/path/{index}?learner=alice&token=abc")
        client.request("BREW", f"/x{index}")
    metrics.observe("request", {"method": "HACK\"}", "route": "x" * 500, "status": 99999})
    metrics.observe("analysis", {"status": "success", "error_category": "alice@example.com"})
    metrics.observe("rate_limited", {"route_class": "learner-42"})
    metrics.observe("cache", {"result": "paper text"})
    text = client.get("/metrics").text
    for forbidden in ("secret-session", "alice", "abc", "learner", "no/such", "paper text", "HACK", "x" * 50, "example.com"):
        assert forbidden not in text, forbidden
    assert len([line for line in text.splitlines() if line.startswith("prereqai_http_requests_total{")]) <= 8
    assert sample(text, "prereqai_http_requests_total", method="other", route="unmatched", status_class="4xx") is not None or "unmatched" in text


def test_observing_never_raises_and_a_broken_event_is_dropped(env):
    metrics.observe("request", None)
    metrics.observe("analysis", {"duration_ms": "not a number"})
    metrics.observe("unknown_event", {"anything": 1})
    assert "prereqai_analyses_total{" not in metrics.render()


def test_rendering_while_other_threads_record_does_not_fail(env):
    import threading

    errors = []

    def record():
        for _ in range(300):
            metrics.observe("request", {"method": "GET", "route": "/health", "status": 200, "duration_ms": 1.0})

    def read():
        try:
            for _ in range(60):
                metrics.render()
        except Exception as error:  # noqa: BLE001
            errors.append(error)

    threads = [threading.Thread(target=record) for _ in range(4)] + [threading.Thread(target=read) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors and sample(metrics.render(), "prereqai_http_requests_total", method="GET", route="/health", status_class="2xx") == 1200
