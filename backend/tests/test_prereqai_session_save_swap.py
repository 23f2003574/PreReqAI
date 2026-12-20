"""A session save swaps its temp file in through filelock.replace_file, which retries the Windows 'access denied' that a scanner holding the old file causes; a raw replace failed once and left the earlier title on disk."""
import importlib
import json

import pytest

sm = importlib.import_module("backend.session.session_manager")  # the package re-exports a manager instance under the module's name
SessionManager = sm.SessionManager

pytestmark = pytest.mark.prereqai


def test_a_save_swaps_the_file_through_the_retrying_replace(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path))
    calls, real = [], sm.replace_file
    monkeypatch.setattr(sm, "replace_file", lambda source, target: (calls.append((source.name, target.name)), real(source, target))[1])
    manager = SessionManager()
    session = manager.create(paper_title="first", report={"paper": {"title": "t"}}, paper=None)
    assert manager.save(session)
    session.paper_title = "first-again"
    assert manager.save(session) and len(calls) >= 2
    saved = json.loads(next(tmp_path.glob("*.session")).read_bytes())
    assert saved["session"]["f"]["paper_title"] == "first-again" and not list(tmp_path.glob("*.tmp"))


def test_a_swap_that_keeps_failing_reports_a_failed_save(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path))
    monkeypatch.setattr(sm, "replace_file", lambda source, target: (_ for _ in ()).throw(PermissionError("denied")))
    manager = SessionManager()
    assert manager.save(manager.create(paper_title="x", report={"paper": {"title": "t"}}, paper=None)) is False
    assert not list(tmp_path.glob("*.tmp"))
