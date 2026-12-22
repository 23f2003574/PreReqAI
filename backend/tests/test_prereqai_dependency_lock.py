"""The lockfiles are hash-pinned and complete, and the audit gate fails on a vulnerable pin."""
import json
import shutil
from pathlib import Path

import pytest

from backend import dependency_lock as dl

pytestmark = pytest.mark.prereqai
ROOT = Path(__file__).resolve().parents[2]


def test_the_committed_lockfiles_are_sound():
    assert dl.check(ROOT) == []


def test_every_locked_package_is_pinned_with_hashes_and_the_runtime_ones_are_present():
    entries = dl.parse_lock((ROOT / "requirements.lock").read_text())
    assert None not in entries and all(hashes >= 1 for versions in entries.values() for _, hashes in versions)
    assert {"fastapi", "uvicorn", "pymupdf", "pdfplumber", "python-multipart", "requests", "urllib3"} <= set(entries)


def test_the_dev_lock_contains_the_runtime_lock_and_the_test_tools():
    runtime, dev = dl.parse_lock((ROOT / "requirements.lock").read_text()), dl.parse_lock((ROOT / "requirements-dev.lock").read_text())
    assert set(runtime) <= set(dev) and {"pytest", "pytest-xdist", "reportlab"} <= set(dev) and "pytest" not in runtime  # development stays out of the production install


def test_the_browser_lock_adds_playwright():
    assert "playwright" in dl.parse_lock((ROOT / "requirements-browser.lock").read_text())


def copy_root(tmp_path):
    for name in (*(a for a, _ in dl.PAIRS), *(b for _, b in dl.PAIRS)):
        shutil.copy(ROOT / name, tmp_path / name)
    return tmp_path


def test_an_unpinned_line_and_a_missing_package_are_reported(tmp_path):
    root = copy_root(tmp_path)
    lock = (root / "requirements.lock").read_text()
    (root / "requirements.lock").write_text("fastapi>=0.115\n" + lock)
    assert any("fastapi>=0.115" in p and "not pinned" in p for p in dl.check(root))
    (root / "requirements.lock").write_text("\n".join(line for line in lock.splitlines() if not line.startswith("requests==")) + "\n")
    assert any("requests is required by requirements.txt but is not locked" in p for p in dl.check(root))


def test_a_pin_without_a_hash_is_reported(tmp_path):
    root = copy_root(tmp_path)
    (root / "requirements.lock").write_text((root / "requirements.lock").read_text() + "\nzzz==1.0\n")
    assert any("zzz==1.0 has no hash" in p for p in dl.check(root))


def test_a_missing_lockfile_is_reported(tmp_path):
    root = copy_root(tmp_path)
    (root / "requirements-dev.lock").unlink()
    assert any("requirements-dev.lock is missing" in p for p in dl.check(root))


SEEDED = {"dependencies": [{"name": "requests", "version": "2.19.0", "vulns": [{"id": "PYSEC-2018-28", "fix_versions": ["2.20.0"]}]}, {"name": "fastapi", "version": "0.165.0", "vulns": []}]}


def test_the_audit_gate_fails_on_a_seeded_vulnerable_pin_and_passes_a_clean_report():
    problems = dl.audit(SEEDED)
    assert problems == ["requests==2.19.0: PYSEC-2018-28 (fixed in: 2.20.0)"]
    assert dl.audit({"dependencies": [{"name": "fastapi", "version": "1", "vulns": []}]}) == [] and dl.audit(json.dumps({"dependencies": []})) == []


def _pillow(*fixes, advisory="GHSA-rr9w-vmjp-9cg9"):
    return {"dependencies": [{"name": "pillow", "version": "13.0.0", "vulns": [{"id": advisory, "fix_versions": list(fixes)}]}]}


def test_an_accepted_advisory_passes_only_until_a_fixed_version_exists_and_covers_nothing_else(tmp_path, capsys):
    assert dl.audit(_pillow()) == [] and dl.audit(_pillow("13.0.1")) == ["pillow==13.0.0: GHSA-rr9w-vmjp-9cg9 (fixed in: 13.0.1)"]
    assert len(dl.audit(_pillow(advisory="GHSA-other"))) == 1
    (tmp_path / "audit.json").write_text(json.dumps(_pillow()))
    assert dl.main(["audit", str(tmp_path / "audit.json")]) == 0 and "accepted while it has no fixed version" in capsys.readouterr().err


def test_the_reason_the_pillow_advisory_is_accepted_holds():
    import pdfplumber

    sources = [p for folder in (ROOT / "backend", ROOT / "frontend", Path(pdfplumber.__file__).parent) for p in folder.rglob("*.py") if "tests" not in p.parts and p.name != "dependency_lock.py"]
    assert len(sources) > 100 and [str(p) for p in sources if "ImageMath" in p.read_text(encoding="utf-8", errors="ignore")] == []


def test_the_command_line_exit_codes(tmp_path, capsys):
    report = tmp_path / "audit.json"
    report.write_text(json.dumps(SEEDED))
    assert dl.main(["audit", str(report)]) == 1 and "PYSEC-2018-28" in capsys.readouterr().err
    report.write_text(json.dumps({"dependencies": []}))
    assert dl.main(["audit", str(report)]) == 0 and dl.main(["check", str(ROOT)]) == 0 and dl.main([]) == 2


def test_the_workflows_install_only_from_hashed_lockfiles_and_audit_them():
    text = "".join(p.read_text() for p in (ROOT / ".github" / "workflows").glob("*.yml"))
    for line in text.splitlines():
        if "pip install" in line and "-r " in line:
            assert "--require-hashes" in line and ".lock" in line, line
    assert "pip-audit" in text and "dependency_lock audit" in text and "dependency_lock check" in text
    assert (ROOT / ".github" / "dependabot.yml").read_text().count("package-ecosystem") >= 2
