"""A saved session file cannot run code when loaded: only this project's own classes are restored, other globals are refused."""
import dataclasses
import enum
import io
import os
import pickle
import sys

import pytest

from backend.session import session_manager
from backend.session.learning_session import LearningSession
from backend.session.session_manager import _SessionUnpickler, _session_classes

pytestmark = pytest.mark.prereqai

PROOF = "executed"


class _Malicious:
    def __reduce__(self):  # what an attacker's file would contain: a call run at load time
        return (exec, (f"import os; os.environ['{PROOF}'] = '1'",))


def test_a_malicious_pickle_is_not_executed_and_reads_as_unreadable(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path))
    monkeypatch.delenv(PROOF, raising=False)
    session_manager.sessions.clear()
    sid = "33333333-3333-4333-8333-333333333333"
    path = tmp_path / f"{sid}.session"
    payload = pickle.dumps(_Malicious())
    path.write_bytes(payload)

    assert session_manager.get(sid) is None
    assert PROOF not in os.environ
    assert path.read_bytes() == payload  # kept for diagnosis


def test_a_system_call_payload_is_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path))
    session_manager.sessions.clear()
    sid = "44444444-4444-4444-8444-444444444444"
    marker = tmp_path / "pwned"
    class Evil:
        def __reduce__(self):
            return (os.system, (f"touch {marker}",))
    (tmp_path / f"{sid}.session").write_bytes(pickle.dumps(Evil()))
    assert session_manager.get(sid) is None and not marker.exists()


def test_a_real_saved_session_still_restores_with_its_content(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path))
    session = session_manager.create("Paper", {"a": 1})
    session_manager.sessions.clear()
    restored = session_manager.get(session.session_id)
    assert restored is not None and restored.paper_title == "Paper" and restored.report == {"a": 1}


# The restricted unpickler once accepted any class of any backend.* module (importing the module if needed): a file could construct a service, an engine or a lock with arguments of its choosing.
# Only the session's own data classes (reachable from LearningSession's annotations) and the containers pickle names globally are accepted now.
UNRELATED = "55555555-5555-4555-8555-555555555555"


def _unpickle(raw):
    return _SessionUnpickler(io.BytesIO(raw)).load()


def _legacy(tmp_path, monkeypatch, report, protocol=pickle.DEFAULT_PROTOCOL):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path))
    session = session_manager.create("Legacy paper", report)
    session.schema_version = 3
    path = tmp_path / f"{session.session_id}.session"
    path.write_bytes(pickle.dumps(session, protocol=protocol))
    session_manager.sessions.clear()
    return session.session_id, path


def test_an_unrelated_backend_class_is_refused_even_inside_a_real_session(tmp_path, monkeypatch):
    from backend.ingestion.pdf_ingestion_engine import RawDocument

    stowaway = RawDocument.__new__(RawDocument)  # a backend dataclass that is not session data
    sid, path = _legacy(tmp_path, monkeypatch, {"extra": stowaway})
    with pytest.raises(pickle.UnpicklingError, match="RawDocument"):
        _unpickle(path.read_bytes())
    assert session_manager.get(sid) is None  # unreadable, never half-loaded
    assert path.read_bytes()[:1] != b"{"  # and not rewritten


@pytest.mark.parametrize("module, name", [
    ("backend.ingestion.pdf_ingestion_engine", "PDFIngestionEngine"),  # a service class
    ("backend.session.session_manager", "SessionManager"),
    ("backend.api_auth", "check"),  # a function
    ("backend.session.session_manager", "_SessionUnpickler"),
    ("builtins", "eval"), ("os", "system"), ("builtins", "getattr"), ("copyreg", "__newobj__"),
])
def test_globals_that_are_not_session_data_are_refused(module, name):
    payload = b"\x80\x02c" + f"{module}\n{name}\n".encode() + b")\x81."
    with pytest.raises(pickle.UnpicklingError, match="refused"):
        _unpickle(payload)


def test_a_file_cannot_make_the_loader_import_a_module(monkeypatch):
    module = "backend.agent_orchestration.service"
    monkeypatch.delitem(sys.modules, module, raising=False)
    with pytest.raises(pickle.UnpicklingError):
        _unpickle(b"\x80\x02c" + f"{module}\nAgentOrchestrationService\n".encode() + b")\x81.")
    assert module not in sys.modules


@pytest.mark.parametrize("protocol", [0, 1, 2, 3, 4, 5])
def test_legacy_sessions_of_every_pickle_protocol_still_migrate_with_their_containers(tmp_path, monkeypatch, protocol):
    report = {"tags": {"a", "b"}, "frozen": frozenset({1, 2}), "pair": (1, "x"), "nested": [{"k": 1.5}], "none": None}
    sid, path = _legacy(tmp_path, monkeypatch, report, protocol)
    restored = session_manager.get(sid)
    assert restored is not None and restored.paper_title == "Legacy paper" and restored.report == report
    assert isinstance(restored, LearningSession) and path.read_bytes()[:1] == b"{"  # migrated to the JSON format


@pytest.mark.parametrize("payload", [b"\x80\x05", b"\x80\x04\x95\x10\x00\x00\x00\x00\x00\x00\x00", b"garbage that is not a pickle", pickle.dumps(["a", "list"]), pickle.dumps({"session_id": UNRELATED})])
def test_corrupt_and_unexpected_payloads_read_as_unreadable(tmp_path, monkeypatch, payload):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path))
    session_manager.sessions.clear()
    (tmp_path / f"{UNRELATED}.session").write_bytes(payload)
    assert session_manager.get(UNRELATED) is None


def test_the_allowed_classes_are_the_sessions_own_data_classes():
    allowed = _session_classes()
    assert ("backend.session.learning_session", "LearningSession") in allowed and ("backend.models.paper", "Paper") in allowed
    assert all(dataclasses.is_dataclass(cls) or issubclass(cls, enum.Enum) for cls in allowed.values())
    assert all(module.startswith("backend.") for module, _ in allowed)
    assert ("backend.ingestion.pdf_ingestion_engine", "RawDocument") not in allowed
