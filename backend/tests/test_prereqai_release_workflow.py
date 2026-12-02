"""The release workflow (.github/workflows/release.yml) and its version gate (backend/release_check.py): structure, least privilege, no publishing for pull requests or dry runs, and a tag that must match the version. No release tag is created
by these tests, and the publishing path itself runs only on GitHub when a tag is pushed."""
import re
import subprocess
import sys
from pathlib import Path

import pytest

from backend import release_check
from backend.tests import workflow_model as wf
from backend.version import __version__

pytestmark = pytest.mark.prereqai
ROOT = Path(__file__).resolve().parents[2]
RELEASE = wf.load("release.yml")
TEXT = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
JOBS = RELEASE["jobs"]


def test_the_version_gate_accepts_exactly_the_projects_version_with_a_v():
    assert release_check.check(f"v{__version__}") == (True, __version__)
    for tag in ("v0.1.1", "v9.9.9", f"{__version__}", f"v{__version__}-rc1", f"v{__version__}.1", "v1", "vx.y.z", "", None, f"V{__version__}", f"v{__version__}\n"):
        assert release_check.check(tag)[0] is False, tag


def test_the_version_gate_command_exits_zero_one_or_two():
    def run(*args):
        return subprocess.run([sys.executable, "-m", "backend.release_check", *args], cwd=ROOT, capture_output=True, text=True, timeout=60)

    ok = run(f"v{__version__}")
    assert ok.returncode == 0 and ok.stdout.strip() == __version__
    bad = run("v0.0.0")
    assert bad.returncode == 1 and "backend/version.py says" in bad.stderr and bad.stdout == ""
    assert run().returncode == 2 and run("a", "b").returncode == 2


def test_the_workflow_runs_for_version_tags_and_by_hand_only_never_for_a_pull_request():
    triggers = RELEASE["on"]
    assert set(triggers) == {"push", "workflow_dispatch"} and triggers["push"]["tags"] == ["v*"] and "branches" not in triggers["push"]
    assert "pull_request" not in TEXT and "pull_request_target" not in TEXT and "workflow_run" not in TEXT


def test_the_dry_run_is_the_default_of_a_manual_run_and_publishes_nothing():
    inputs = RELEASE["on"]["workflow_dispatch"]["inputs"]
    assert inputs["dry_run"]["default"] is True and inputs["dry_run"]["type"] == "boolean"
    publish = RELEASE["env"]["PUBLISH"]
    assert "github.event_name == 'push'" in publish and "refs/tags/v" in publish  # only a tag push publishes, whatever dry_run says
    guarded = [step for job in JOBS.values() for step in wf.steps(job) if "env.PUBLISH == 'true'" in str(step.get("if", ""))]
    names = " ".join(str(s.get("name", "")) for s in guarded)
    assert "Log in to GHCR" in names and "Build-provenance attestation" in names and "Create the release" in names
    build = wf.find_step(JOBS["image"], "docker/build-push-action")
    assert "env.PUBLISH == 'true'" in str(build["with"]["push"]) and "env.PUBLISH != 'true'" in str(build["with"]["load"])


def test_permissions_are_read_only_by_default_and_each_job_asks_only_for_what_it_writes():
    assert RELEASE["permissions"] == {"contents": "read"}
    assert "permissions" not in JOBS["verify"]  # the checks run with the workflow's read-only token
    assert JOBS["image"]["permissions"] == {"contents": "read", "packages": "write", "id-token": "write", "attestations": "write"}
    assert JOBS["archive"]["permissions"] == {"contents": "write"}


def test_no_secret_but_the_workflow_token_is_used_and_checkouts_keep_no_credentials():
    assert set(re.findall(r"secrets\.([A-Z_]+)", TEXT)) == {"GITHUB_TOKEN"}
    for job in JOBS.values():
        checkout = next(s for s in wf.steps(job) if str(s.get("uses", "")).startswith("actions/checkout"))
        assert checkout["with"]["persist-credentials"] is False


def test_tag_and_ref_names_are_never_spliced_into_a_script():
    for job in JOBS.values():
        for step in wf.steps(job):
            assert "${{ github.ref_name }}" not in str(step.get("run", "")) and "${{ inputs.tag }}" not in str(step.get("run", "")), step.get("name")


def test_every_action_is_pinned_to_a_version_not_a_branch():
    uses = re.findall(r"uses:\s*(\S+)", TEXT)
    assert uses and all(re.fullmatch(r"[\w.\-/]+@(v\d+|[0-9a-f]{40})", u) for u in uses), uses


def test_the_version_is_checked_first_and_every_other_job_needs_it():
    verify = wf.find_step(JOBS["verify"], "python -m backend.release_check")
    assert verify is not None and "REQUESTED" in str(verify["env"])
    assert JOBS["image"]["needs"] == "verify" and JOBS["archive"]["needs"] == "verify"
    checks = wf.find_step(JOBS["verify"], "-m prereqai")["run"]
    for needed in ("-m prereqai backend/tests", "test_api_generation_", "prereqai_eval --gate", "dependency_lock check"):
        assert needed in checks, needed


def test_the_image_comes_from_the_repository_dockerfile_with_an_sbom_and_provenance():
    build = wf.find_step(JOBS["image"], "docker/build-push-action")["with"]
    assert build["file"] == "Dockerfile" and build["provenance"] == "mode=max" and build["sbom"] is True
    assert re.search(r"@sha256:[0-9a-f]{64}", (ROOT / "Dockerfile").read_text())  # the base the workflow builds is pinned by digest
    sbom = wf.find_step(JOBS["image"], "anchore/sbom-action")["with"]
    assert sbom["format"] == "spdx-json" and sbom["output-file"].endswith(".spdx.json")
    attest = wf.find_step(JOBS["image"], "actions/attest-build-provenance")
    assert attest["with"]["push-to-registry"] is True and "steps.build.outputs.digest" in attest["with"]["subject-digest"]


def test_the_source_archive_is_a_git_archive_with_a_verified_checksum():
    step = wf.find_step(JOBS["archive"], "git archive")["run"]
    assert "git archive --format=tar.gz" in step and "sha256sum" in step and "sha256sum -c" in step
    upload = wf.find_step(JOBS["archive"], "actions/upload-artifact")
    assert "prereqai-*.tar.gz.sha256" in str(upload["with"]["path"])
    release = wf.find_step(JOBS["archive"], "gh release create")["run"]
    assert "--verify-tag" in release and ".sha256" in release


def test_the_checklist_documents_the_process_and_no_release_tag_exists():
    text = (ROOT / "docs" / "release-checklist.md").read_text(encoding="utf-8")
    assert "Publishing a release" in text and "dry_run" in text and "gh attestation verify" in text and "No release tag has been created yet" in text
