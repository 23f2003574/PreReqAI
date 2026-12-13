"""The shipped-gate report the tests share is computed in a fresh interpreter, so what a test worker has cached or set cannot change its verdict (backend/tests/shipped_gate.py).

CI saw `test_the_provisional_scores_of_the_gate_are_unchanged_by_this_section` fail with only `assert (False)` on Python 3.10 and 3.14 shard 3, while the same gate passed in its own job: the report was computed in
whichever worker asked first, from that worker's module caches. These tests show that the in-process gate does read those caches, that the shared report is computed elsewhere from the session's starting
environment and only once per run, and that a failed gate assertion names its checks."""
import json
import os
import subprocess

import pytest

from backend.ingestion.document_metadata_extractor import DocumentMetadata
from backend.models import Paper
from backend.prereqai_eval import gate, retrieval_real
from backend.tests import shipped_gate

pytestmark = pytest.mark.prereqai


def _empty_paper(paper_id):
    """A real `Paper` that a degraded pipeline could have produced: it survives conftest's clean-up of stand-ins, which keeps every `Paper`."""
    return Paper(source_path=f"{paper_id}.pdf", metadata=DocumentMetadata(paper_id, "", "", "", "", "", 1))


def test_the_in_process_gate_reads_whatever_the_worker_has_cached(monkeypatch):
    ids = {q["paper"] for q in retrieval_real.load()["questions"]}
    for paper_id in ids:
        monkeypatch.setitem(gate._PAPERS, paper_id, _empty_paper(paper_id))
    checks = []
    gate.real_retrieval_checks(checks, gate.load_thresholds()["retrieval_real"])
    assert gate.failed_checks({"checks": checks})  # the same code, fed this worker's cache, fails: which is why the shared report must not be computed here


def _fake_run(calls, report):
    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        return subprocess.CompletedProcess(argv, 0 if report["passed"] else 1, stdout=json.dumps(report), stderr="")
    return run


def test_the_shared_report_comes_from_a_fresh_interpreter_with_the_starting_environment(tmp_path, monkeypatch):
    monkeypatch.setitem(gate._PAPERS, "dpo", _empty_paper("dpo"))  # a polluted cache in this process ...
    monkeypatch.setenv("PREREQAI_POLLUTED_BY_A_TEST", "1")  # ... and an environment changed by a test
    calls = []
    report = shipped_gate.shipped_report(tmp_path, run=_fake_run(calls, {"passed": True, "checks": []}))
    assert report == {"passed": True, "checks": []} and len(calls) == 1
    argv, kwargs = calls[0]
    assert argv[1:] == ["-m", "backend.prereqai_eval", "--gate", "--json"] and kwargs["cwd"] == str(shipped_gate.REPOSITORY)
    assert "PREREQAI_POLLUTED_BY_A_TEST" not in kwargs["env"] and kwargs["env"].get("PREREQAI_ALLOW_TESTSERVER") == shipped_gate.PRISTINE_ENV.get("PREREQAI_ALLOW_TESTSERVER")
    assert "PREREQAI_POLLUTED_BY_A_TEST" in os.environ  # the test's own environment is untouched


def test_the_report_is_computed_once_per_run_and_read_by_every_other_worker(tmp_path):
    calls = []
    first = shipped_gate.shipped_report(tmp_path, run=_fake_run(calls, {"passed": True, "checks": [], "n": 1}))
    second = shipped_gate.shipped_report(tmp_path, run=_fake_run(calls, {"passed": False, "checks": [], "n": 2}))
    assert first == second and first["n"] == 1 and len(calls) == 1 and not list(tmp_path.glob("*.part"))


def test_a_gate_process_that_crashes_is_an_error_not_a_report(tmp_path):
    def crashed(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 2, stdout="", stderr="Traceback: boom")

    with pytest.raises(shipped_gate.GateRunError, match="exited 2"):
        shipped_gate.shipped_report(tmp_path, run=crashed)
    assert not (tmp_path / "shipped-gate-report.json").exists()


def test_the_run_folder_is_shared_by_xdist_workers_and_private_to_a_run(tmp_path_factory, monkeypatch):
    base = tmp_path_factory.getbasetemp()
    monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw1")
    assert shipped_gate.run_folder(tmp_path_factory) == base.parent
    monkeypatch.delenv("PYTEST_XDIST_WORKER")
    assert shipped_gate.run_folder(tmp_path_factory) == base  # without xdist the parent is shared by every earlier run: never reuse it


def test_a_failed_gate_names_each_failing_check():
    report = {"passed": False, "checks": [{"group": "retrieval_real", "metric": "questions", "value": 12.0, "threshold": 30.0, "passed": False},
                                          {"group": "math_real", "metric": "recall", "value": 0.99, "threshold": 0.95, "passed": True}]}
    assert gate.failed_checks(report) == [("retrieval_real", "questions", 12.0, 30.0)]
    with pytest.raises(AssertionError, match=r"retrieval_real.*questions"):
        assert report["passed"], gate.failed_checks(report)
