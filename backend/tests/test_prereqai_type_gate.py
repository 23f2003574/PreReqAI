"""The type-checking gate: the two crash risks it found are fixed, its scope is documented, and CI runs it."""
import socket
from pathlib import Path

import pytest

from backend.ingestion import doi_resolver
from backend.ingestion.research_source_detector import ResearchSourceDetector

pytestmark = pytest.mark.prereqai
ROOT = Path(__file__).resolve().parents[2]


def _resolves_to(monkeypatch, *addresses):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443)) for address in addresses])


def test_a_resolved_address_that_is_a_number_does_not_crash_the_public_host_check(monkeypatch):
    _resolves_to(monkeypatch, 134744072)  # 8.8.8.8 as an integer: it has no .split
    assert doi_resolver.is_public_https_url("https://example.org/paper.pdf") is True
    _resolves_to(monkeypatch, 2130706433)  # 127.0.0.1
    assert doi_resolver.is_public_https_url("https://example.org/paper.pdf") is False


def test_text_addresses_with_a_zone_are_still_judged(monkeypatch):
    _resolves_to(monkeypatch, "2606:4700:4700::1111")
    assert doi_resolver.is_public_https_url("https://example.org/p.pdf") is True
    _resolves_to(monkeypatch, "fe80::1%eth0")
    assert doi_resolver.is_public_https_url("https://example.org/p.pdf") is False
    _resolves_to(monkeypatch, "8.8.8.8", "10.0.0.1")
    assert doi_resolver.is_public_https_url("https://example.org/p.pdf") is False


@pytest.mark.parametrize("text, kind, identifier", [("arXiv:1706.03762", "arxiv", "1706.03762"), ("10.1145/3292500.3330701", "doi", "10.1145/3292500.3330701")])
def test_source_detection_still_reads_arxiv_ids_and_dois(text, kind, identifier):
    found = ResearchSourceDetector().detect(text)
    assert found.source_type == kind and found.identifier.endswith(identifier)


def test_the_gate_scope_is_documented_and_never_blanket_exempts_a_module():
    config = (ROOT / "mypy.ini").read_text(encoding="utf-8")
    assert "ignore_errors" not in config.replace("# ", "").split("[mypy]", 1)[1] and "warn_unused_ignores = True" in config and "Scope:" in config
    assert not [line for line in config.splitlines() if line.startswith("[mypy-")]
    for package in ("backend/api", "backend/ingestion", "backend/tutor", "backend/prerequisites", "backend/concepts"):
        assert package in config


def test_ci_runs_mypy_with_the_pinned_dev_lock():
    workflow = (ROOT / ".github" / "workflows" / "prereqai.yml").read_text(encoding="utf-8")
    job = workflow.split("\n  mypy:\n", 1)[1].split("\n  frontend:", 1)[0]
    assert "python -m mypy" in job and "requirements-dev.lock" in job
    assert "mypy==" in (ROOT / "requirements-dev.lock").read_text(encoding="utf-8")
