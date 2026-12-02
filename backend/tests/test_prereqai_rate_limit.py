"""Budgets for analysis, tutor questions and profile imports: the N+1th request is refused with a meaningful Retry-After, the window expires, /health is exempt, the count is shared by processes and cannot be sidestepped by
headers or path spellings."""
import os
import subprocess
import sys
import threading

import pytest
from starlette.testclient import TestClient

from backend import api_auth, rate_limit
from backend.main import app

pytestmark = [pytest.mark.prereqai, pytest.mark.usefixtures("hang_guard")]


@pytest.fixture
def env(tmp_path, monkeypatch):
    for name in (*rate_limit.CLASSES.values(), rate_limit.WINDOW_ENV, api_auth.TOKEN_ENV, api_auth.REQUIRE_ENV, api_auth.PROXY_ENV):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(rate_limit.DIR_ENV, str(tmp_path / "rate"))
    monkeypatch.setenv(api_auth.DIR_ENV, str(tmp_path / "auth"))
    monkeypatch.setenv("PREREQAI_ALLOW_TESTSERVER", "1")
    return monkeypatch


def question(client, session="x", **kw):
    return client.post(f"/api/session/{session}/question", json={"question": "what?"}, **kw)


def test_nothing_is_limited_unless_a_budget_is_set(env):
    client = TestClient(app)
    assert all(question(client).status_code != 429 for _ in range(30))


def test_the_next_request_after_the_budget_gets_429_with_a_retry_after(env):
    env.setenv("PREREQAI_RATE_QUESTION", "3")
    client = TestClient(app)
    assert [question(client).status_code == 429 for _ in range(3)] == [False] * 3
    refused = question(client)
    assert refused.status_code == 429 and 1 <= int(refused.headers["retry-after"]) <= 60 and refused.json()["stage"] == "rate_limit"


def test_the_window_expires(env):
    env.setenv("PREREQAI_RATE_QUESTION", "1")
    clock = [1000.0]
    env.setattr(rate_limit, "_clock", lambda: clock[0])
    assert rate_limit.hit("question", "c") == 0
    wait = rate_limit.hit("question", "c")
    assert wait == 60
    clock[0] += 30
    assert rate_limit.hit("question", "c") == 30  # the oldest request leaves the window in 30 more seconds
    clock[0] += 31
    assert rate_limit.hit("question", "c") == 0


def test_a_refused_request_does_not_extend_the_wait(env):
    env.setenv("PREREQAI_RATE_QUESTION", "1")
    clock = [0.0]
    env.setattr(rate_limit, "_clock", lambda: clock[0])
    rate_limit.hit("question", "c")
    for step in range(5):
        clock[0] += 10
        rate_limit.hit("question", "c")
    clock[0] = 61
    assert rate_limit.hit("question", "c") == 0


def test_each_class_and_each_client_has_its_own_budget(env):
    env.setenv("PREREQAI_RATE_QUESTION", "1")
    env.setenv("PREREQAI_RATE_IMPORT", "1")
    assert rate_limit.hit("question", "a") == 0 and rate_limit.hit("import", "a") == 0 and rate_limit.hit("question", "b") == 0
    assert rate_limit.hit("question", "a") > 0


def test_health_and_other_routes_are_exempt(env):
    env.setenv("PREREQAI_RATE_QUESTION", "1")
    client = TestClient(app)
    assert all(client.get("/health").status_code == 200 for _ in range(30)) and client.get("/api/session").status_code == 200


def test_analysis_and_import_routes_are_limited(env):
    env.setenv("PREREQAI_RATE_ANALYZE", "1")
    env.setenv("PREREQAI_RATE_IMPORT", "1")
    client = TestClient(app)
    assert client.post("/api/prerequisites/analyze").status_code != 429
    assert client.post("/api/prerequisites/analyze").status_code == 429
    assert client.post("/api/profiles/me/import", json={}).status_code != 429
    assert client.post("/api/profiles/me/import", json={}).status_code == 429


@pytest.mark.parametrize("path", ["/api/session/x/question/", "/api//session/x/question", "/api/session/x/question//"])
def test_path_spellings_do_not_step_outside_the_budget(path):
    assert rate_limit.classify("POST", path) == "question"


def test_other_methods_and_look_alike_paths_are_not_classified():
    assert rate_limit.classify("GET", "/api/session/x/question") is None
    assert rate_limit.classify("POST", "/api/session/x/question/extra") is None and rate_limit.classify("POST", "/api/prerequisites/analyze/x") is None


def test_a_forged_forwarded_header_does_not_change_the_client_unless_a_proxy_is_trusted(env):
    env.setenv("PREREQAI_RATE_QUESTION", "2")
    client = TestClient(app)
    codes = [question(client, headers={"X-Forwarded-For": f"10.0.0.{n}"}).status_code for n in range(3)]
    assert codes[2] == 429  # every request is the same peer, whatever it claims
    env.setenv(api_auth.PROXY_ENV, "1")
    assert question(client, headers={"X-Forwarded-For": "6.6.6.6, 10.9.9.9"}).status_code != 429  # behind the proxy, its appended address names the client


def test_invalid_tokens_never_use_up_the_budget_of_the_valid_token(env):
    env.setenv(api_auth.TOKEN_ENV, "good")
    env.setenv("PREREQAI_RATE_QUESTION", "2")
    env.setenv(api_auth.MAX_FAILURES_ENV, "1000")
    client = TestClient(app)
    for _ in range(10):
        assert question(client, headers={"Authorization": "Bearer bad"}).status_code == 403
    ok = {"Authorization": "Bearer good"}
    assert [question(client, headers=ok).status_code == 429 for _ in range(2)] == [False, False]
    assert question(client, headers=ok).status_code == 429


def test_concurrent_requests_never_exceed_the_budget(env):
    env.setenv("PREREQAI_RATE_QUESTION", "5")
    results = []
    threads = [threading.Thread(target=lambda: results.append(rate_limit.hit("question", "c"))) for _ in range(20)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results.count(0) == 5


def test_the_budget_is_shared_by_processes(tmp_path):
    env = {**os.environ, rate_limit.DIR_ENV: str(tmp_path / "r"), "PREREQAI_RATE_QUESTION": "3", "TMPDIR": str(tmp_path)}
    code = "from backend import rate_limit as r\nprint(r.hit('question','c'))\n"
    outs = [subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=30).stdout.strip() for _ in range(5)]
    assert outs[:3] == ["0", "0", "0"] and all(int(o) > 0 for o in outs[3:])


def test_unusable_settings_are_reported_and_leave_the_route_unlimited(env):
    env.setenv("PREREQAI_RATE_QUESTION", "lots")
    assert rate_limit.limit("question") == 0 and "PREREQAI_RATE_QUESTION='lots'" in rate_limit.misconfiguration()[0]
    assert "warnings" in TestClient(app).get("/health").json()


def test_an_unusable_shared_file_is_logged_and_counting_continues_in_the_process(env, tmp_path, caplog):
    blocker = tmp_path / "f"
    blocker.write_text("x")
    env.setenv(rate_limit.DIR_ENV, str(blocker / "sub"))
    env.setenv("PREREQAI_RATE_QUESTION", "1")
    rate_limit._local.clear()
    with caplog.at_level("ERROR", logger="prereqai.ratelimit"):
        assert rate_limit.hit("question", "c") == 0 and rate_limit.hit("question", "c") > 0
    assert "cannot be used" in caplog.text
    rate_limit._local.clear()


# -- secure defaults and the routes added with them ------------------------------------------------------------------------------------------------------------------------------------------

NEW_ROUTES = {"diagnostic": ("GET", "/api/session/x/diagnostic/question"), "diagnostic_answer": ("POST", "/api/session/x/diagnostic/answer"), "quiz_answer": ("POST", "/api/session/x/paper-quiz/answer"),
              "review_grade": ("POST", "/api/review/grade"), "plan_start": ("POST", "/api/session/x/plan-start")}


def test_the_new_route_classes_are_recognised_with_their_methods_and_spellings():
    assert rate_limit.classify("GET", "/api/session/x/diagnostic/question") == "diagnostic" and rate_limit.classify("POST", "/api/session/x/diagnostic/answer") == "diagnostic"
    assert rate_limit.classify("POST", "/api/session/x/paper-quiz/answer") == "quiz_answer" and rate_limit.classify("POST", "/api/review/grade/") == "review_grade"
    assert rate_limit.classify("POST", "//api/session/x/plan-start") == "plan_start" and rate_limit.classify("POST", "/api/review/answer") == "review_grade"
    assert rate_limit.classify("GET", "/api/session/x/plan-start") is None and rate_limit.classify("POST", "/api/session/x/diagnostic/question") is None


def test_local_use_has_no_default_budgets(env):
    assert all(rate_limit.limit(name) == 0 for name in rate_limit.CLASSES)


def test_requiring_authentication_turns_the_documented_defaults_on_and_an_explicit_zero_opts_out(env):
    env.setenv("PREREQAI_REQUIRE_AUTH", "1")
    assert {name: rate_limit.limit(name) for name in rate_limit.CLASSES} == rate_limit.DEFAULTS
    env.setenv("PREREQAI_RATE_ANALYZE", "0")
    assert rate_limit.limit("analyze") == 0 and rate_limit.limit("question") == rate_limit.DEFAULTS["question"]
    env.setenv("PREREQAI_RATE_QUESTION", "nonsense")
    assert rate_limit.limit("question") == rate_limit.DEFAULTS["question"]  # an unusable setting never silently removes the protection
    env.setenv("PREREQAI_RATE_QUESTION", "5")
    assert rate_limit.limit("question") == 5


@pytest.mark.parametrize("klass", sorted(NEW_ROUTES))
def test_every_new_class_answers_429_with_retry_after_when_its_budget_is_spent(env, klass):
    env.setenv("PREREQAI_RATE_" + {"diagnostic": "DIAGNOSTIC", "diagnostic_answer": "DIAGNOSTIC", "quiz_answer": "QUIZ_ANSWER", "review_grade": "REVIEW_GRADE", "plan_start": "PLAN_START"}[klass], "2")
    client = TestClient(app)
    method, path = NEW_ROUTES[klass]
    codes = [client.request(method, path, json={} if method == "POST" else None).status_code for _ in range(3)]
    assert codes[:2] != [429, 429] and 429 not in codes[:2] and codes[2] == 429
    refused = client.request(method, path, json={} if method == "POST" else None)
    assert refused.status_code == 429 and int(refused.headers["retry-after"]) >= 1


def test_the_budgets_of_two_named_principals_are_separate_even_from_one_address(env, tmp_path):
    env.setenv("PREREQAI_API_TOKENS", "alice:alice-token-0001,bob:bobby-token-0002")
    env.setenv("PREREQAI_RATE_PLAN_START", "1")
    client = TestClient(app, base_url="http://127.0.0.1:8000")
    alice, bob = {"Authorization": "Bearer alice-token-0001"}, {"Authorization": "Bearer bobby-token-0002"}
    assert client.post("/api/session/x/plan-start", json={}, headers=alice).status_code != 429
    assert client.post("/api/session/x/plan-start", json={}, headers=alice).status_code == 429
    assert client.post("/api/session/x/plan-start", json={}, headers=bob).status_code != 429  # Alice's spent budget is not Bob's


def test_the_container_requires_authentication_so_it_has_the_default_budgets():
    from pathlib import Path

    dockerfile = (Path(__file__).resolve().parents[2] / "Dockerfile").read_text()
    assert "PREREQAI_REQUIRE_AUTH=1" in dockerfile and "PREREQAI_RATE_" not in dockerfile.replace("PREREQAI_RATE_DIR", "")  # the defaults come from the code, not from values baked into the image


def test_ready_shows_an_unauthenticated_caller_only_the_status(env):
    env.setenv("PREREQAI_API_TOKEN", "ready-token-1234")
    client = TestClient(app, base_url="http://127.0.0.1:8000")
    anonymous = client.get("/ready")
    assert anonymous.json() == {"status": "ready"} and anonymous.status_code == 200
    assert "auth" not in anonymous.text and "checks" not in anonymous.text
    wrong = client.get("/ready", headers={"Authorization": "Bearer wrong-token-xxxx"})
    assert wrong.json() == {"status": "ready"}
    full = client.get("/ready", headers={"Authorization": "Bearer ready-token-1234"}).json()
    assert full["auth"] == "enabled" and "checks" in full


def test_ready_keeps_the_full_report_where_no_authentication_is_configured(env):
    body = TestClient(app, base_url="http://127.0.0.1:8000").get("/ready").json()
    assert body["auth"] == "disabled" and "checks" in body


def test_ready_hides_a_broken_authentication_setting_from_anonymous_callers(env):
    env.setenv("PREREQAI_REQUIRE_AUTH", "1")  # required, but no token configured: misconfigured
    anonymous = TestClient(app, base_url="http://127.0.0.1:8000").get("/ready")
    assert set(anonymous.json()) == {"status"} and "misconfigured" not in anonymous.text
