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


PLATFORM_MARKERS = ("filelock", "private_dir", "replace_file", "tempfile", "os.replace", "token_registry", "question_flags")
# Test files that touch files or temporary directories but are deliberately not run on Windows and macOS, each with the reason.
PLATFORM_EXCLUSIONS = {
    "test_prereqai_ci_coverage.py": "reads the repository's own workflow text; no platform behaviour",
    "test_prereqai_runtime_image.py": "stages the Docker runtime image, which is built on Linux only",
    "test_prereqai_start_methods.py": "multiprocessing start-method test that already runs in the Linux matrix and is covered on the platforms by the lock stress job",
    "test_prereqai_cli_parity.py": "compares CLI and HTTP output of one analysis; the quickstart step already runs the CLI on both platforms",
    "test_prereqai_analysis_jobs.py": "job lifecycle with in-process threads; the persisted job records are covered by test_prereqai_shared_jobs.py",
    "test_prereqai_http_diagnostics.py": "HTTP error wording; no file-system behaviour beyond a temporary directory",
    "test_prereqai_pdf_guard_upload.py": "upload validation of generated PDFs; byte-level, not platform dependent",
    "test_prereqai_unwritable_cache.py": "relies on POSIX permission bits to make a directory unwritable",
    "test_prereqai_upload_error_paths.py": "HTTP error mapping of uploads; temporary files only",
    "test_prereqai_upload_hardening.py": "upload validation; byte-level, not platform dependent",
    "test_prereqai_upload_limit.py": "upload size limit; byte-level, not platform dependent",
}


def platform_sensitive_tests():
    return sorted(p.name for p in (ROOT / "backend" / "tests").glob("test_prereqai_*.py") if any(m in p.read_text(encoding="utf-8") for m in PLATFORM_MARKERS))


def test_every_platform_sensitive_test_runs_on_windows_and_macos_or_is_excluded_with_a_reason():
    text = job("platforms")
    missing = [name for name in platform_sensitive_tests() if name not in text and name not in PLATFORM_EXCLUSIONS]
    assert not missing, f"add these to the platforms job or to PLATFORM_EXCLUSIONS with a reason: {missing}"


def test_the_exclusion_list_has_reasons_and_no_stale_or_redundant_entries():
    text = job("platforms")
    names = set(platform_sensitive_tests())
    for name, reason in PLATFORM_EXCLUSIONS.items():
        assert len(reason) > 20, name
        assert name in names, f"{name} is no longer platform sensitive: remove its exclusion"
        assert name not in text, f"{name} runs on the platforms: remove its exclusion"


def test_the_token_registry_and_question_flag_tests_run_on_both_platforms():
    text = job("platforms")
    assert "test_prereqai_token_registry.py" in text and "test_prereqai_quiz_provenance.py" in text
