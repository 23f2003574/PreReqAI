"""The regression gate on the shipped pipeline and thresholds, computed once per test run in a fresh process.

`gate.run_gate()` reads module-level caches (the analysed real papers in gate._PAPERS, the BM25 indexes, section and sentence caches, lru caches) and the process environment. Inside a pytest worker those can already
hold what an earlier test file left there (a paper analysed while a stage was patched, an environment variable set by a session fixture), so the verdict depended on which files shared the worker: CI saw `passed: False`
on Python 3.10 and 3.14 shard 3 while the same gate passed in its own job. Here the gate runs as `python -m backend.prereqai_eval --gate --json` in a new interpreter, from the repository root, with the environment
the test session STARTED with, so no state of the test process can reach it. The JSON report is kept in the run's shared temporary folder under a cross-process lock: the first worker to ask computes it, every other
worker of the same run reads the same file."""
import json
import os
import subprocess
import sys
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[2]
PRISTINE_ENV = dict(os.environ)  # imported by conftest before it sets anything: the environment the test session started with
LOCK_SECONDS = 3600.0  # a worker waits while another computes the report (about 13 minutes on a CI runner)
TIMEOUT_SECONDS = 3000.0


class GateRunError(RuntimeError):
    pass


def command():
    return [sys.executable, "-m", "backend.prereqai_eval", "--gate", "--json"]


def compute(run=subprocess.run):
    """The gate report from a fresh interpreter. Exit code 1 is a failed gate (the report says which checks); anything else without a report is an error of its own."""
    env = {**PRISTINE_ENV, "PYTHONDONTWRITEBYTECODE": PRISTINE_ENV.get("PYTHONDONTWRITEBYTECODE", "1")}
    done = run(command(), cwd=str(REPOSITORY), env=env, capture_output=True, text=True, timeout=TIMEOUT_SECONDS)
    if done.returncode not in (0, 1):
        raise GateRunError(f"the gate process exited {done.returncode}: {(done.stderr or '')[-2000:]}")
    try:
        return json.loads(done.stdout)
    except ValueError as error:
        raise GateRunError(f"the gate process printed no JSON report ({error}): {(done.stderr or '')[-2000:]}") from None


def shipped_report(folder, run=subprocess.run):
    """The report, computed at most once for `folder` (the run's shared temporary folder) by whichever process asks first."""
    from backend.filelock import locked

    target = Path(folder) / "shipped-gate-report.json"
    with locked(target, timeout=LOCK_SECONDS):
        if not target.exists():
            report = compute(run)
            partial = target.with_suffix(".part")
            partial.write_text(json.dumps(report), encoding="utf-8")
            partial.replace(target)
    return json.loads(target.read_text(encoding="utf-8"))


def run_folder(tmp_path_factory):
    """The temporary folder shared by every process of this test run: the parent of a worker's own folder under pytest-xdist, the session's folder otherwise (never the folder shared by all runs)."""
    base = tmp_path_factory.getbasetemp()
    return base.parent if os.environ.get("PYTEST_XDIST_WORKER") else base
