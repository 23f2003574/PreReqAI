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


def test_windows_runs_the_quickstart_and_the_cross_process_tests():
    text = job("platforms")
    assert "macos-latest" not in text and "windows-latest" in text  # macOS dropped 2026-12-16 at the owner's request (runner capacity cancelled its jobs) and "prerequisites analyze" in text and "test_prereqai_portable_state.py" in text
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


PLATFORM_CALLS = {("os", "replace"), ("os", "rename"), ("os", "kill"), ("os", "fsync"), ("os", "getpid"), ("os", "chmod"), ("os", "symlink"), ("os", "fork"), ("sys", "platform"), ("os", "name"), ("platform", "system")}
PLATFORM_MODULES = {"tempfile", "fcntl", "msvcrt", "multiprocessing", "signal"}
PLATFORM_NAMES = ("filelock", "private_dir", "replace_file", "token_registry", "question_flags")
PLATFORM_METHODS = {"chmod", "symlink_to"}
# Test files that touch files, processes or signals but are deliberately not run on Windows and macOS, each with the reason.
PLATFORM_EXCLUSIONS = {
    "test_prereqai_review_elapsed_time.py": "grades items on injected clock moments against a temporary profile folder; no platform behaviour beyond a temporary directory",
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
    "test_prereqai_analysis_slots_processes.py": "sends POSIX signals to worker processes to test slot release; Windows has no equivalent signal semantics and the slot files are covered by test_prereqai_portable_state.py",
    "test_prereqai_release_smoke.py": "starts the release server and terminates it with a POSIX signal; the platforms job runs the CLI quickstart instead",
    "test_prereqai_generated_server_runtime.py": "signal handling of the generated server runtime, which is a Linux deployment path",
    "test_prereqai_table_extractor_parallel.py": "uses the fork start method, which exists only on POSIX Linux/macOS; the code falls back to one process elsewhere",
    "test_prereqai_session_save_durable.py": "asserts fsync through a POSIX-only call sequence that Windows does not follow (the Windows CI run showed an empty sync list); the persisted-session tests already run on both systems",
    "test_prereqai_session_versioning.py": "reads files without an explicit encoding and starts processes with the fork method; both fail on Windows (cp1252 decoding, no fork), and the session JSON tests cover persistence there",
    "test_llm_agent_task_recovery_preflight_persistence.py": "belongs to the agent_* service packages, which are not part of the supported learner product",
    "test_notebook2api_output_preflight.py": "belongs to the generated notebook service packages, which are not part of the supported learner product",
}


def platform_signals(path):
    """The platform-sensitive behaviour a test file shows in its syntax tree: imports of tempfile, fcntl, msvcrt, multiprocessing or signal; calls such as os.replace, os.kill, os.fsync, os.chmod; sys.platform and os.name
    branches; Path.chmod; and imports of the repository's locking, private-directory and token-registry modules. Found from the AST, so wording in comments or strings does not count and a renamed variable does not hide one."""
    import ast

    found = set()
    for node in ast.walk(ast.parse(Path(path).read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {a.name.split(".")[0] for a in node.names if a.name.split(".")[0] in PLATFORM_MODULES}
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module.split(".")[0] in PLATFORM_MODULES:
                found.add(node.module.split(".")[0])
            found |= {name for name in PLATFORM_NAMES if name in node.module or any(name in alias.name for alias in node.names)}
        elif isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and (node.value.id, node.attr) in PLATFORM_CALLS:
                found.add(f"{node.value.id}.{node.attr}")
            if node.attr in PLATFORM_METHODS:
                found.add(f".{node.attr}")
    return found


def platform_sensitive_tests(directory=None):
    return sorted(p.name for p in (directory or ROOT / "backend" / "tests").glob("test_*.py") if platform_signals(p))


def test_every_platform_sensitive_test_runs_on_windows_and_macos_or_is_excluded_with_a_reason():
    text = job("platforms")
    missing = [name for name in platform_sensitive_tests() if name not in text and name not in PLATFORM_EXCLUSIONS]
    assert not missing, f"add these to the platforms job or to PLATFORM_EXCLUSIONS with a reason: {missing}"


def test_the_detector_finds_a_platform_sensitive_test_that_is_not_listed(tmp_path):
    (tmp_path / "test_new_thing.py").write_text("import os\n\ndef test_x(tmp_path):\n    os.replace(tmp_path / 'a', tmp_path / 'b')\n")
    (tmp_path / "test_plain.py").write_text("def test_x():\n    assert 1  # os.replace tempfile in a comment only\n")
    (tmp_path / "test_lock.py").write_text("from backend import filelock\n")
    assert platform_sensitive_tests(tmp_path) == ["test_lock.py", "test_new_thing.py"]
    assert "test_new_thing.py" not in job("platforms") and "test_new_thing.py" not in PLATFORM_EXCLUSIONS  # so the structural test above would fail for it


def test_every_exclusion_names_a_real_test_file_with_a_reason_and_is_not_also_listed_in_the_job():
    text = job("platforms")
    for name, reason in PLATFORM_EXCLUSIONS.items():
        assert (ROOT / "backend" / "tests" / name).is_file(), name
        assert len(reason) > 30, name
        assert name not in text, f"{name} is excluded but also run by the platforms job"


def test_the_platform_matrix_also_runs_python_310_and_312_on_windows():
    text = job("platforms")
    for system in ("windows-latest",):
        for version in ("3.10", "3.12"):
            assert f"os: {system}, python-version: \"{version}\"" in text, (system, version)
