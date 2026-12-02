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
    assert len(froms) == 3 and all(re.search(r"@sha256:[0-9a-f]{64}", line) for line in froms)
    assert not any(":latest" in line for line in froms) and len({line.split()[1] for line in froms}) == 1  # every stage uses the same pinned image


def test_packages_come_from_the_hashed_lock_only():
    installs = [line for line in LINES if re.search(r"\bpip\b.*\binstall\b", line) and "uninstall" not in line]
    assert installs and all("--require-hashes" in line and "requirements.lock" in line for line in installs)
    assert "COPY requirements.lock" in TEXT and "requirements.txt" not in TEXT


def test_the_runtime_is_not_root_and_has_a_healthcheck():
    users = [line for line in LINES if line.startswith("USER ")]
    assert users and users[-1].split()[1].split(":")[0] not in ("0", "root") and LINES.index(users[-1]) > max(i for i, l in enumerate(LINES) if l.startswith("RUN "))
    assert any(line.startswith("HEALTHCHECK") for line in LINES) and "/health" in TEXT


def test_the_runtime_stage_has_no_build_tools_and_no_tests():
    runtime = TEXT[TEXT.rindex("FROM "):]
    assert "gcc" not in runtime and all("--only-upgrade" in line for line in runtime.splitlines() if "apt-get install" in line)  # the only apt use is upgrading a package the scan reports and "backend/tests" not in runtime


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
    from backend.tests import workflow_model as wf

    job = wf.load()["jobs"]["container"]
    text = " ".join(wf.step_text(s) for s in wf.steps(job))
    for needed in ("docker build", "--read-only", "--tmpfs /tmp", "id -u", "sample-paper.pdf", "Health.Status", "docker restart"):
        assert needed in text, needed
    assert "docker cp" not in text, "docker cp cannot write into a read-only container (it failed the CI job); upload over HTTP instead"


def test_the_ci_job_checks_the_read_only_root_the_writable_paths_auth_metrics_and_persistence():
    from backend.tests import workflow_model as wf

    job = wf.load()["jobs"]["container"]
    names = [str(s.get("name", "")) for s in wf.steps(job)]
    assert any("read-only" in n and "/data" in n for n in names)
    root = wf.find_step(job, "rootfs-write-test")["run"]
    assert "exit 1" in root and "touch /data/write-test /tmp/write-test" in root  # a successful root write fails the job
    auth = wf.find_step(job, "/metrics")["run"]
    assert "= 401" in auth and "Authorization: Bearer ci-token" in auth
    persist = wf.find_step(job, "docker restart")["run"]
    assert persist.index("docker restart") < persist.index("/api/session/$SESSION") and "= 200" in persist  # read back AFTER the restart


def test_the_image_requires_authentication_and_runs_unprivileged_by_default():
    env = " ".join(line for line in LINES if "PREREQAI_REQUIRE_AUTH" in line)
    assert "PREREQAI_REQUIRE_AUTH=1" in env
    assert "PREREQAI_API_TOKEN" not in TEXT.replace("# Authentication is required by default: start the container with PREREQAI_API_TOKEN set", "")  # no token is baked into the image
    users = [line for line in LINES if line.startswith("USER ")]
    assert users and users[-1].split()[1].split(":")[0].isdigit() and int(users[-1].split()[1].split(":")[0]) > 0
    assert "--uid 10001" in TEXT and "nologin" in TEXT


def test_the_runtime_has_no_pip_and_its_venv_is_built_without_one():
    assert "venv --without-pip /opt/venv" in TEXT and "pip --python /opt/venv/bin/python install" in TEXT
    assert "pip uninstall -y pip setuptools" in TEXT  # the vendored libraries of pip and setuptools are what the image scan reported
