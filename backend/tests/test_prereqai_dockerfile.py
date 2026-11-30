"""The product Dockerfile: pinned base by digest, hash-pinned install, unprivileged user, healthcheck, nothing writable but /data and /tmp. The build and the container run are the CI `container` job."""
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.prereqai
ROOT = Path(__file__).resolve().parents[2]
TEXT = (ROOT / "Dockerfile").read_text()
LINES = [line.strip() for line in TEXT.splitlines() if line.strip() and not line.strip().startswith("#")]


def test_every_base_image_is_pinned_by_digest_and_none_floats():
    froms = [line for line in LINES if line.upper().startswith("FROM ")]
    assert len(froms) == 2 and all(re.search(r"@sha256:[0-9a-f]{64}", line) for line in froms)
    assert not any(":latest" in line for line in froms) and len({line.split()[1] for line in froms}) == 1  # both stages use the same pinned image


def test_packages_come_from_the_hashed_lock_only():
    installs = [line for line in LINES if "pip install" in line]
    assert installs and all("--require-hashes" in line and "requirements.lock" in line for line in installs)
    assert "COPY requirements.lock" in TEXT and "requirements.txt" not in TEXT


def test_the_runtime_is_not_root_and_has_a_healthcheck():
    users = [line for line in LINES if line.startswith("USER ")]
    assert users and users[-1].split()[1].split(":")[0] not in ("0", "root") and LINES.index(users[-1]) > max(i for i, l in enumerate(LINES) if l.startswith("RUN "))
    assert any(line.startswith("HEALTHCHECK") for line in LINES) and "/health" in TEXT


def test_the_runtime_stage_has_no_build_tools_and_no_tests():
    runtime = TEXT[TEXT.rindex("FROM "):]
    assert "apt-get" not in runtime and "gcc" not in runtime and "backend/tests" not in runtime


def test_state_goes_to_data_and_tmp_and_authentication_is_required():
    env = " ".join(line for line in LINES if line.startswith("ENV") or line.startswith("PREREQAI") or "PREREQAI_" in line)
    assert "PREREQAI_REQUIRE_AUTH=1" in env and "PYTHONDONTWRITEBYTECODE=1" in env
    for name in ("SESSION_DIR", "PROFILE_DIR", "ANALYSIS_CACHE_DIR", "CACHE_DIR"):
        assert re.search(rf"PREREQAI_{name}=/data/", env), name
    for name in ("JOBS_DIR", "SLOTS_DIR", "AUTH_DIR", "RATE_DIR"):
        assert re.search(rf"PREREQAI_{name}=/tmp/", env), name
    assert 'VOLUME ["/data"]' in TEXT and "chmod 0700 /data" in TEXT


def test_the_context_excludes_secrets_history_and_tests_but_keeps_the_runtime_lock():
    ignore = (ROOT / ".dockerignore").read_text().split()
    assert {".git", "backend/tests", ".venv"} <= set(ignore) and "!requirements.lock" in ignore


def test_the_settings_the_image_sets_exist_in_the_code():
    code = "".join(p.read_text(errors="ignore") for p in (ROOT / "backend").rglob("*.py") if "tests" not in p.parts)
    for name in re.findall(r"(PREREQAI_[A-Z_]+)=", TEXT):
        assert name in code, name


def test_the_ci_job_builds_runs_read_only_and_analyses_the_sample():
    workflow = (ROOT / ".github" / "workflows" / "prereqai.yml").read_text()
    job = workflow[workflow.index("  container:"):]
    for needed in ("docker build", "--read-only", "--tmpfs /tmp", "id -u", "sample-paper.pdf", "Health.Status"):
        assert needed in job, needed
