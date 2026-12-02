"""The security-scanning workflow (.github/workflows/security.yml): triggers, least privilege, pinned actions, the severity policy and the exception file. The scans themselves run on GitHub."""
import re
from pathlib import Path

import pytest

from backend.tests import workflow_model as wf

pytestmark = pytest.mark.prereqai
ROOT = Path(__file__).resolve().parents[2]
TEXT = (ROOT / ".github" / "workflows" / "security.yml").read_text(encoding="utf-8")
MODEL = wf.load("security.yml")
JOBS = MODEL["jobs"]


def test_it_runs_on_pushes_to_main_pull_requests_and_weekly_and_never_with_pull_request_target():
    triggers = MODEL["on"]
    assert set(triggers) == {"push", "pull_request", "schedule"} and triggers["push"]["branches"] == ["main"]
    assert "pull_request_target" not in TEXT and "workflow_run" not in TEXT and re.search(r'cron: "\d+ \d+ \* \* \d"', TEXT)


def test_the_default_permission_is_read_only_and_only_codeql_may_write_security_events():
    assert MODEL["permissions"] == {"contents": "read"}
    assert JOBS["codeql"]["permissions"] == {"contents": "read", "actions": "read", "security-events": "write"}
    assert "permissions" not in JOBS["image"]  # the image scan needs no write access at all


def test_no_secret_is_used_and_checkouts_keep_no_credentials():
    assert "secrets." not in TEXT
    for job in JOBS.values():
        checkout = next(s for s in wf.steps(job) if str(s.get("uses", "")).startswith("actions/checkout"))
        assert checkout["with"]["persist-credentials"] is False


def test_a_fork_pull_request_does_not_reach_the_job_that_needs_a_write_token():
    condition = str(JOBS["codeql"]["if"])
    assert "github.event.pull_request.head.repo.full_name == github.repository" in condition and "github.event_name != 'pull_request'" in condition


def test_every_action_is_pinned_to_a_version():
    uses = re.findall(r"uses:\s*(\S+)", TEXT)
    assert uses and all(re.fullmatch(r"[\w.\-/]+@(v\d+(\.\d+\.\d+)?|\d+\.\d+\.\d+|[0-9a-f]{40})", u) for u in uses), uses


def test_codeql_scans_python_with_the_extended_security_queries_and_uploads_under_a_category():
    init = wf.find_step(JOBS["codeql"], "codeql-action/init")["with"]
    assert init["languages"] == "python" and init["queries"] == "security-extended"
    assert wf.find_step(JOBS["codeql"], "codeql-action/analyze")["with"]["category"] == "/language:python"


def test_the_image_scan_builds_the_repository_dockerfile_and_fails_on_fixable_high_and_critical_findings():
    assert "docker build -t prereqai:scan ." in wf.find_step(JOBS["image"], "docker build")["run"]
    scan = wf.find_step(JOBS["image"], "aquasecurity/trivy-action")["with"]
    assert scan["severity"] == "HIGH,CRITICAL" and scan["exit-code"] == "1" and scan["ignore-unfixed"] is True and scan["vuln-type"] == "os,library"
    assert scan["image-ref"] == "prereqai:scan" and scan["trivyignores"] == ".trivyignore"
    assert wf.step_index(JOBS["image"], "docker build") < wf.step_index(JOBS["image"], "aquasecurity/trivy-action")


def test_the_exception_file_holds_no_unjustified_entry_and_none_is_accepted_today():
    lines = (ROOT / ".trivyignore").read_text(encoding="utf-8").splitlines()
    entries = [line for line in lines if line.strip() and not line.startswith("#")]
    assert entries == [], "an accepted exception needs a justified, dated comment above it; none is accepted today"
    previous = None
    for line in lines:
        if line.strip() and not line.startswith("#"):
            assert previous and previous.startswith("#") and re.search(r"\d{4}-\d{2}-\d{2}", previous), line
        previous = line


def test_the_severity_policy_is_documented():
    text = (ROOT / "docs" / "deployment.md").read_text(encoding="utf-8")
    assert "HIGH or CRITICAL finding that has a fix fails the job" in text and ".trivyignore" in text and "Nothing is suppressed" in text
