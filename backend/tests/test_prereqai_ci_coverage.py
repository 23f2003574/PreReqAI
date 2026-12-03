"""CI covers what the project documents: every supported Python, the frontend tests, a lint gate that the code passes, and macOS and Windows."""
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.prereqai
ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = (ROOT / ".github" / "workflows" / "prereqai.yml").read_text()


def job(name):
    start = WORKFLOW.index(f"\n  {name}:")
    following = [WORKFLOW.find(f"\n  {other}:", start + 1) for other in ("prereqai", "backend-suite", "browser", "ocr", "regression-gate", "dependencies", "container", "lint", "mypy", "frontend", "platforms")]
    return WORKFLOW[start:min([i for i in following if i > 0] or [len(WORKFLOW)])]


def test_the_python_matrix_covers_every_supported_minor_version_in_both_suites():
    assert WORKFLOW.count('python-version: ["3.10", "3.11", "3.12", "3.13", "3.14"]') == 2 and "3.10" in (ROOT / "README.md").read_text()


def test_the_frontend_tests_run_and_a_skip_fails_the_job():
    text = job("frontend")
    assert "pytest frontend/tests" in text and "skipped == 0" in text


def test_the_lint_job_runs_ruff_on_the_directories_the_gate_below_checks():
    text = job("lint")
    assert "ruff check" in text and "frontend" in text and "backend/api" in text and "backend/*.py" in text


def test_macos_and_windows_run_the_quickstart_and_the_cross_process_tests():
    text = job("platforms")
    assert "macos-latest" in text and "windows-latest" in text and "prerequisites analyze" in text and "test_prereqai_portable_state.py" in text
    assert "continue-on-error" not in text  # Windows blocks like the other platforms: its process probe no longer sends CTRL_C_EVENT
    assert "timeout-minutes: 25" in text  # a hang is stopped long before the six-hour default
    for name in ("private_directories", "session_persistence", "learner_profile", "principals", "account_data", "storage_bounds", "shared_jobs", "shared_metrics", "metrics_readiness"):
        assert f"test_prereqai_{name}.py" in text, name  # the persistence, isolation, jobs and metrics tests run on both platforms


def test_the_product_code_passes_the_f_rule_lint_gate():
    pytest.importorskip("ruff")
    command = [sys.executable, "-m", "ruff", "check", "--no-cache", "backend/api", "backend/ingestion", "backend/parsing", "backend/prerequisites", "backend/tutor", "backend/pipeline", "backend/prereqai_eval",
               "backend/resources", "backend/reporting", "backend/models", "backend/concepts", "backend/engine", "backend/workflows", "backend/platform", "frontend",
               *[str(p.relative_to(ROOT)) for p in (ROOT / "backend").glob("*.py")]]
    done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr


def test_the_ruff_configuration_enforces_only_the_f_rules():
    config = (ROOT / "ruff.toml").read_text()
    assert 'select = ["F"]' in config and "__init__.py" in config
