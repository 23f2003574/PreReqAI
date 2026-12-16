import json
import os
from pathlib import Path


import pytest

from backend.tests import shipped_gate  # first, so it records the environment before this file changes it

os.environ.setdefault("PREREQAI_ENABLE_RECOVERY_API", "1")  # the recovery-decision API is opt-in; its endpoint tests import backend.main with it on (test_prereqai_recovery_api_optin.py checks the default in a fresh process)

from backend.ingestion.arxiv_resolver import ArxivResolver

os.environ["PREREQAI_ALLOW_TESTSERVER"] = "1"  # the test client's Host is "testserver", accepted only when this is set (see backend/security.py)


@pytest.fixture(autouse=True)
def _no_real_backoff_sleep(monkeypatch):
    """The arXiv download retries transient errors after 1s and 3s; tests that simulate a failing download
    must not wait that out for real (the retry logic itself is tested in test_prereqai_arxiv_recovery.py)."""
    monkeypatch.setattr(ArxivResolver, "RETRY_DELAYS", (0, 0))


from backend import mastery_model  # noqa: E402

SHIPPED_RAPID_GUESS_SECONDS = mastery_model.RAPID_GUESS_SECONDS


@pytest.fixture(autouse=True)
def _answers_at_a_human_pace(monkeypatch):
    """A test client answers a served question within milliseconds, which the rapid-guess rule (mastery_model.rapid_guess) would leave out of the evidence; tests that are not about that rule
    answer as a reading learner would. Tests of the rule request the `rapid_guessing` fixture, which restores the shipped threshold."""
    monkeypatch.setattr(mastery_model, "RAPID_GUESS_SECONDS", 0.0)


@pytest.fixture
def rapid_guessing(monkeypatch):
    """The shipped rapid-guess threshold, for the tests of that rule (see _answers_at_a_human_pace)."""
    monkeypatch.setattr(mastery_model, "RAPID_GUESS_SECONDS", SHIPPED_RAPID_GUESS_SECONDS)
    return SHIPPED_RAPID_GUESS_SECONDS


@pytest.fixture(autouse=True)
def _parse_in_process_by_default(monkeypatch):
    """Most tests patch pipeline stages or OCR in this process, which a worker process cannot see; the worker path is tested by test_prereqai_isolated_parse.py, which removes this."""
    monkeypatch.setenv("PREREQAI_PARSE_INPROCESS", "1")


@pytest.fixture(autouse=True)
def _quotable_cache_does_not_outlive_its_test():
    """backend/evidence keeps each paper's quotable sentences while the paper lives. Papers analysed once per worker are shared by many tests, so an entry computed while one test had patched or edited something would reach the next test on that worker, whichever files share it (the shard). Every test starts and ends with the cache empty."""
    import sys

    module = sys.modules.get("backend.evidence")
    if module is not None:
        module._QUOTABLE_CACHE.clear()
    yield
    module = sys.modules.get("backend.evidence")
    if module is not None:
        module._QUOTABLE_CACHE.clear()


@pytest.fixture(autouse=True)
def _gate_paper_cache_holds_only_real_papers():
    """The regression gate caches the analysed real papers in a module-level dict (backend/prereqai_eval/gate.py `_PAPERS`). A test that patches the pipeline caches stand-in papers there, which a later gate test on the same worker
    would then read: whether that happens depends on which files share a worker, i.e. on the shard. Stand-ins are removed after every test; real papers stay cached (analysing six PDFs is slow). A real Paper analysed
    while a pipeline stage is patched cannot be told apart here, so a test that patches analysis and runs the gate gives it a cache of its own (monkeypatch.setattr(gate, "_PAPERS", {})), as the regression-gate test does."""
    yield
    import sys

    gate = sys.modules.get("backend.prereqai_eval.gate")
    if gate is not None and gate._PAPERS:
        from backend.models import Paper

        for paper_id in [key for key, paper in gate._PAPERS.items() if not isinstance(paper, Paper)]:
            del gate._PAPERS[paper_id]


@pytest.fixture(autouse=True)
def _own_analysis_slots(monkeypatch, tmp_path_factory):
    """The analysis slots are shared by every process on the computer (backend/analysis_slots.py); parallel test workers must not take each other's slots."""
    monkeypatch.setenv("PREREQAI_SLOTS_DIR", str(tmp_path_factory.mktemp("slots")))


@pytest.fixture(autouse=True)
def _own_auth_failures(monkeypatch, tmp_path_factory):
    """Wrong-token counters are shared by every process on the computer (backend/api_auth.py); a test must start with none and parallel test workers must not count each other's."""
    monkeypatch.setenv("PREREQAI_AUTH_DIR", str(tmp_path_factory.mktemp("auth")))


@pytest.fixture(autouse=True)
def _empty_analysis_cache(monkeypatch):
    """The analysis cache is a process-wide singleton: an earlier test's analysis of the bundled paper must not stand in for the pipeline run a
    later test (stage cancellation, time limits, patched stages) is about. The cache's own tests fill it on purpose."""
    from backend.analysis_cache import analysis_cache

    monkeypatch.delenv("PREREQAI_ANALYSIS_CACHE_DIR", raising=False)
    analysis_cache.clear()


@pytest.fixture(autouse=True)
def _run_from_the_repository_root(monkeypatch):
    """Tests name the bundled examples by repository-relative paths ("examples/prerequisites/sample-paper.pdf"), as the README
    does; pytest started from another directory (an IDE, CI with a different working-directory) must not break them."""
    monkeypatch.chdir(Path(__file__).resolve().parents[2])


PREREQAI_TEST_FILES = ("test_prerequisite_endpoint.py",)


def pytest_collection_modifyitems(items):
    """`pytest -m prereqai` runs the PreReqAI product tests (the release checks) without the large unrelated suites."""
    for item in items:
        name = item.path.name
        if name.startswith("test_prereqai_") or name in PREREQAI_TEST_FILES:
            item.add_marker(pytest.mark.prereqai)


@pytest.fixture
def hang_guard():
    """A test that waits for ever (a lock that is never released, a process that never answers) dumps every thread's stack and ends the run after HANG_SECONDS, so a hang in CI names its cause instead of stalling until the job timeout."""
    import faulthandler

    faulthandler.dump_traceback_later(HANG_SECONDS, exit=True)
    yield
    faulthandler.cancel_dump_traceback_later()


HANG_SECONDS = 240


@pytest.fixture(autouse=True, scope="session")
def _metrics_folder(tmp_path_factory):
    """Every test process (each xdist worker) keeps its metrics counters in a folder of its own, never in the shared temporary folder where another run's workers could be merged in."""
    import os

    os.environ.setdefault("PREREQAI_METRICS_DIR", str(tmp_path_factory.mktemp("metrics")))
    yield


@pytest.fixture(scope="session")
def _shipped_gate_run(tmp_path_factory):
    """The regression gate on the shipped pipeline and thresholds, computed once per test run in a fresh interpreter (backend/tests/shipped_gate.py), so the caches and environment of this worker cannot change its
    verdict. A test that changes the pipeline or the thresholds and expects the gate to react (test_a_real_regression_fails_the_gate_with_the_names_of_what_went_wrong) calls gate.run_gate() itself."""
    return shipped_gate.shipped_report(shipped_gate.run_folder(tmp_path_factory))


@pytest.fixture
def gate_report(_shipped_gate_run):
    """A private deep copy of the session's gate report, so a test that mutates it cannot change what another test reads."""
    import copy

    return copy.deepcopy(_shipped_gate_run)


_REVIEW_TEST_MODULES = {"test_prereqai_label_review", "test_prereqai_quiz_provenance", "test_prereqai_review_priority", "test_prereqai_reviewed_evaluation"}


@pytest.fixture(autouse=True)
def _sign_synthetic_human_reviews(request, monkeypatch):
    """In the review-mechanism tests the 'human' reviewers are synthetic. A human sheet needs a reviewer key (backend/prereqai_eval/review.py), so each synthetic reviewer is given one, issued per folder and reused for the same
    name: the same name twice is one key, two names are two keys, exactly as in production. Tests of the key rules themselves call the real functions (test_prereqai_review_identity.py)."""
    if request.module.__name__.rsplit(".", 1)[-1] not in _REVIEW_TEST_MODULES:
        yield
        return
    from backend.prereqai_eval import review

    original, secrets_by = review.import_sheet, {}

    def signed(sheet, folder=None, raw=b""):
        reviewer = (sheet or {}).get("reviewer") or {}
        if isinstance(sheet, dict) and reviewer.get("kind") == "human" and str(reviewer.get("name", "")).strip() and not reviewer.get("key"):
            ident = (str(folder), " ".join(str(reviewer["name"]).split()).lower())
            if ident not in secrets_by:
                secrets_by[ident] = review.issue_key(reviewer["name"], folder)
            sheet = {**sheet, "reviewer": {**reviewer, "key": secrets_by[ident]}}
        return original(sheet, folder, raw=raw)

    monkeypatch.setattr(review, "import_sheet", signed)
    yield


@pytest.fixture(autouse=True, scope="session")
def _validate_responses():
    """The whole suite runs with response validation on: every modelled 200 body is checked against its model (backend/api/schemas.py), so a body that drifts from its contract fails the test that produced it."""
    import os

    os.environ.setdefault("PREREQAI_VALIDATE_RESPONSES", "1")
    yield


def pytest_addoption(parser):
    parser.addoption("--shard", default=None, metavar="I/N", help="run only the I-th of N deterministic shards of the selected tests (whole files, balanced by recorded durations: backend/ci_shards.py); the shards together are the unsharded selection")


def _unit(nodeid, heavy):
    """The scheduling unit of a test: its own node id when it is a recorded heavy test (a single test that takes minutes, so it can sit alone in a shard), else its file (files stay whole, as --dist loadfile needs)."""
    return nodeid if nodeid in heavy else nodeid.split("::")[0]


def _shard_plan(config, items):
    """(index, count, {unit: tests}, shards, weights, unit_of) for --shard; the partition depends only on the selected units and the recorded durations (backend/ci_shards.plan, which --verify uses too)."""
    from backend import ci_shards

    index, count = ci_shards.parse(config.getoption("--shard"))
    recorded = ci_shards.load_recorded(Path(__file__).parent / "shard_weights.json")  # unreadable weights fall back to scheduling by test count
    shards, weights, counts, heavy = ci_shards.plan([item.nodeid for item in items], recorded, count)
    return index, count, counts, shards, weights, heavy


class _ShardPlugin:
    """Registered under its own name (pytest_configure below), so its hooks never replace the marker hook of this file. Under xdist only the workers collect, so each worker hands its shard summary to the
    controller (workeroutput), which prints it: without that the summary never appeared in a CI log (CI runs -n auto)."""

    def __init__(self):
        import time

        self.started = time.time()

    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(self, config, items):
        _apply_shard(config, items)

    def pytest_sessionfinish(self, session):
        info = getattr(session.config, "_prereqai_shard", None)
        if info and hasattr(session.config, "workeroutput"):
            session.config.workeroutput["prereqai_shard"] = json.dumps(info)

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodedown(self, node, error):
        found = getattr(node, "workeroutput", {}).get("prereqai_shard")
        if found and not hasattr(node.config, "_prereqai_shard"):
            node.config._prereqai_shard = json.loads(found)

    def pytest_terminal_summary(self, terminalreporter, exitstatus, config):
        _report_shard(terminalreporter, config, self.started)


def pytest_configure(config):
    config.pluginmanager.register(_ShardPlugin(), "prereqai-shard")


def _apply_shard(config, items):
    """--shard I/N keeps only the files assigned to shard I (after -m / -k have chosen the selection), reports the others as deselected and records the shard's size for the terminal summary and the step summary."""
    if not config.getoption("--shard"):
        return
    index, count, counts, shards, weights, heavy = _shard_plan(config, items)
    mine = set(shards[index - 1])
    kept = [item for item in items if _unit(item.nodeid, heavy) in mine]
    dropped = [item for item in items if _unit(item.nodeid, heavy) not in mine]
    if dropped:
        config.hook.pytest_deselected(items=dropped)
    items[:] = kept
    from backend import ci_shards

    wall = lambda units: round(ci_shards.makespan(units, weights, ci_shards.CI_WORKERS), 1)  # noqa: E731  (the busiest of the CI workers, not the sum)
    config._prereqai_shard = {"shard": f"{index}/{count}", "files": len(mine), "tests": len(kept), "selected_total": len(kept) + len(dropped), "estimated_seconds": wall(shards[index - 1]),
                              "all_shards": [{"shard": i + 1, "files": len(files), "tests": sum(counts[f] for f in files), "estimated_seconds": wall(files)} for i, files in enumerate(shards)]}


def _report_shard(terminalreporter, config, started):
    """Per-shard counts and duration: one line in the log and, on GitHub Actions, a table in the job summary."""
    info = getattr(config, "_prereqai_shard", None)
    if not info:
        return
    import time

    seconds = round(time.time() - started, 1)
    line = f"shard {info['shard']}: {info['tests']} of {info['selected_total']} selected tests in {info['files']} files, estimated {info['estimated_seconds']}s, took {seconds}s"
    terminalreporter.write_sep("=", line)
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if target:
        rows = "\n".join(f"| {r['shard']} | {r['files']} | {r['tests']} | {r['estimated_seconds']} |" for r in info["all_shards"])
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(f"### Shard {info['shard']}\n\n{info['tests']} of {info['selected_total']} selected tests, took {seconds}s\n\n| shard | files | tests | estimated s |\n|---|---|---|---|\n{rows}\n\n")
