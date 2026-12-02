"""Metrics are application-wide: every worker process writes its counters to a shared private folder, and a scrape of any worker merges them (backend/metrics.py)."""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from backend import metrics
from backend.observability import log_event

pytestmark = pytest.mark.prereqai
ROOT = Path(__file__).resolve().parents[2]
WORKER = ("import sys,time\nfrom backend import metrics\nfrom backend.observability import log_event\n"
          "for _ in range(int(sys.argv[1])):\n    log_event('request', method='GET', route='/api/session', status=200, duration_ms=5)\n"
          "log_event('rate_limited', route_class='analyze')\nmetrics._flush()\nprint('done',flush=True)\n"
          "if len(sys.argv) > 2: time.sleep(float(sys.argv[2]))\n")


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv(metrics.DIR_ENV, str(tmp_path / "metrics"))
    metrics.reset()
    return tmp_path / "metrics"


def worker(folder, count, *extra):
    return subprocess.Popen([sys.executable, "-c", WORKER, str(count), *map(str, extra)], cwd=ROOT, env={**os.environ, metrics.DIR_ENV: str(folder)}, stdout=subprocess.PIPE, text=True)


def series(text, name, **labels):
    for line in text.splitlines():
        match = re.match(rf"^{name}(?:\{{(.*)\}})? (\S+)$", line)
        if match and all(f'{k}="{v}"' in (match.group(1) or "") for k, v in labels.items()):
            return float(match.group(2))
    return None


def requests(text):
    return series(text, "prereqai_http_requests_total", method="GET", route="/api/session", status_class="2xx")


def test_a_scrape_reports_the_combined_totals_of_several_real_processes(folder):
    procs = [worker(folder, count, 3) for count in (4, 7, 10)]
    assert all(p.stdout.readline().strip() == "done" for p in procs)  # every worker has flushed and is still running
    log_event("request", method="GET", route="/api/session", status=200, duration_ms=5)  # and this process counts too
    text = metrics.render()
    assert requests(text) == 4 + 7 + 10 + 1
    assert series(text, "prereqai_rate_limited_total", route_class="analyze") == 3
    assert series(text, "prereqai_http_request_duration_seconds_count") == 22
    [p.wait(timeout=30) for p in procs]


def test_the_totals_of_stopped_workers_are_kept_once_and_their_files_are_removed(folder):
    first = worker(folder, 5)
    assert first.stdout.readline().strip() == "done"
    first.wait(timeout=30)
    assert list(folder.glob("w-*.json"))
    assert requests(metrics.render()) == 5
    assert not list(folder.glob("w-*.json")) and (folder / "retired.json").is_file()  # folded into the retired totals
    assert requests(metrics.render()) == 5 and requests(metrics.render()) == 5  # scraping again neither loses nor doubles them
    second = worker(folder, 2)
    second.wait(timeout=30)
    assert requests(metrics.render()) == 7


def test_a_restarted_worker_with_the_same_process_id_is_not_counted_twice(folder, monkeypatch):
    log_event("request", method="GET", route="/api/session", status=200, duration_ms=5)
    metrics._flush()
    assert requests(metrics.render()) == 1  # this worker's file and its live counters are one worker, not two
    monkeypatch.setattr(metrics, "_ident", [os.getpid(), "restarted-run"])  # the same process id after a restart
    with metrics._lock:
        metrics._counters.clear()
        metrics._histograms.clear()
    assert requests(metrics.render()) == 1  # the earlier run's file belongs to a worker that is gone: kept once in the retired totals
    assert (folder / "retired.json").is_file()


def test_concurrent_workers_lose_no_counts(folder):
    procs = [worker(folder, 25) for _ in range(6)]
    [p.wait(timeout=60) for p in procs]
    assert requests(metrics.render()) == 150


def test_a_torn_or_foreign_file_is_ignored(folder):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "w-1-aaaa.json").write_text('{"format": "prereqai-metrics-v1", "counters": [[')
    (folder / "w-2-bbbb.json").write_text(json.dumps({"format": "something-else", "counters": []}))
    log_event("request", method="GET", route="/api/session", status=200, duration_ms=5)
    assert requests(metrics.render()) == 1


def test_labels_stay_bounded_and_carry_nothing_sensitive_after_merging(folder):
    for route in ("/api/session/{session_id}", "/" + "x" * 500, "no-slash", "/api/profiles/{name}"):
        log_event("request", method="BREW", route=route, status=200, duration_ms=1)
    log_event("rate_limited", route_class="alice@example.com")
    folder.mkdir(parents=True, exist_ok=True)
    text = metrics.render()
    assert 'method="other"' in text and 'route_class="other"' in text and "x" * 200 not in text and "alice@example.com" not in text
    assert "no-slash" not in text
    stored = "".join(p.read_text() for p in folder.glob("*.json"))
    assert "alice@example.com" not in stored


def test_the_output_is_still_valid_exposition_text(folder):
    log_event("request", method="GET", route="/health", status=200, duration_ms=3)
    text = metrics.render()
    assert text.endswith("\n") and "# TYPE prereqai_http_requests_total counter" in text and "# TYPE prereqai_http_request_duration_seconds histogram" in text
    for line in text.splitlines():
        assert line.startswith("#") or re.match(r'^[a-z_]+(\{[^}]*\})? [0-9.e+-]+$', line), line


def test_an_unusable_folder_falls_back_to_this_workers_own_counts(tmp_path, monkeypatch):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    monkeypatch.setenv(metrics.DIR_ENV, str(blocker / "nested"))
    metrics._counters.clear()
    log_event("request", method="GET", route="/health", status=200, duration_ms=3)
    assert series(metrics.render(), "prereqai_http_requests_total", route="/health") == 1


def test_the_flush_happens_by_itself_within_the_stated_interval(folder):
    log_event("request", method="GET", route="/api/session", status=200, duration_ms=5)
    deadline = time.time() + 5 * metrics.FLUSH_SECONDS + 5
    while time.time() < deadline and not list(folder.glob("w-*.json")):
        time.sleep(0.05)
    assert list(folder.glob("w-*.json")), "no worker file appeared within the flush interval"
