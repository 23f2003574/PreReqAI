"""A session save retries a swap that Windows refuses transiently (a scanner holding the old file) instead of leaving the earlier save on disk; a swap that keeps failing still reports a failed save."""
import importlib
import json
from pathlib import Path

import pytest

sm = importlib.import_module("backend.session.session_manager")  # the package re-exports a manager instance under the module's name

pytestmark = pytest.mark.prereqai


def _flaky(failures, real=Path.replace):
    state = {"left": failures}

    def replace(self, target):
        if state["left"]:
            state["left"] -= 1
            raise PermissionError("access denied")
        return real(self, target)
    return replace


def test_a_refused_swap_is_retried_and_the_newest_save_lands(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path))
    manager = sm.SessionManager()
    session = manager.create(paper_title="first", report={"paper": {"title": "t"}}, paper=None)
    assert manager.save(session)
    monkeypatch.setattr(sm, "_RETRY_SWAP", True)
    monkeypatch.setattr(Path, "replace", _flaky(3))
    session.paper_title = "first-again"
    assert manager.save(session) is True
    saved = json.loads(next(tmp_path.glob("*.session")).read_bytes())
    assert saved["session"]["f"]["paper_title"] == "first-again" and not list(tmp_path.glob("*.tmp"))


def test_a_swap_that_keeps_failing_reports_a_failed_save(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path))
    manager = sm.SessionManager()
    session = manager.create(paper_title="x", report={"paper": {"title": "t"}}, paper=None)
    monkeypatch.setattr(sm, "_RETRY_SWAP", False)  # POSIX: a PermissionError is real and is not retried
    monkeypatch.setattr(Path, "replace", _flaky(1))
    assert manager.save(session) is False
    assert not list(tmp_path.glob("*.tmp"))
