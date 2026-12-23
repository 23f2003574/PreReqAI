"""The regression gate: it passes on the shipped data, fails on a real regression with an actionable report, keeps real-paper scores provisional until a human approves, and never counts pending or AI-only approvals as human-reviewed."""
import json
import shutil

import pytest

from backend.parsing import scientific_section_parser
from backend.prereqai_eval import benchmark, gate
from backend.prereqai_eval.__main__ import main

pytestmark = pytest.mark.prereqai


@pytest.fixture
def shipped(gate_report):
    return gate_report


def check(report, group, metric):
    return next(c for c in report["checks"] if c["group"] == group and c["metric"] == metric)


def test_the_gate_passes_on_the_shipped_pipeline_and_covers_every_group(shipped):
    assert shipped["passed"], gate.failed_checks(shipped)
    assert {c["group"] for c in shipped["checks"]} == {"text_fixtures", "synthetic_pdf", "synthetic_evidence", "real_papers_provisional", "mastery_simulation", "mastery_misspecification", "claim_grounding", "claim_grounding_heldout", "claim_verdicts", "domain_controls", "misconception_reach", "fixture_locks", "answer_grounding", "heldout_invariants", "retrieval", "prerequisite_graph", "captions", "math_subtopics", "retrieval_real", "math_real", "negative_controls", "prerequisites_real"}
    assert all(c["value"] >= c["threshold"] for c in shipped["checks"]) and len(shipped["checks"]) >= 20, gate.failed_checks(shipped)
    assert check(shipped, "synthetic_evidence", "exact_quotation")["value"] == 1.0 and check(shipped, "real_papers_provisional", "evaluated_papers")["value"] == 3


def test_the_thresholds_file_names_every_metric_the_gate_checks():
    floors = gate.load_thresholds()
    assert floors["format"] == "prereqai-gate-thresholds" and all(0 < v <= 3 for group in ("text_fixtures", "synthetic_pdf", "synthetic_evidence", "real_papers_provisional") for v in floors[group].values())
    with pytest.raises(ValueError):
        gate.load_thresholds(gate.Path(gate.__file__))  # not a thresholds file


def test_a_real_regression_fails_the_gate_with_the_names_of_what_went_wrong(monkeypatch):
    shared, cached = gate._PAPERS, set(gate._PAPERS)
    monkeypatch.setattr(gate, "_PAPERS", {})  # the papers analysed under the patch go into a cache of their own: left in the worker's shared cache they made every later in-process gate on that worker fail retrieval (blinded recall 0.708, MRR 0.594)
    monkeypatch.setattr(scientific_section_parser, "layout_headings", lambda pages: [])  # typography is no longer used to find headings
    report = gate.run_gate()
    assert set(shared) == cached and gate._PAPERS is not shared  # the worker's shared cache was not touched
    failed = [c for c in report["checks"] if not c["passed"]]
    assert not report["passed"] and any(c["group"] == "real_papers_provisional" and c["metric"] == "headings_f1" for c in failed)
    headings = check(report, "real_papers_provisional", "headings_f1")
    assert headings["value"] < headings["threshold"] and "chain-of-thought" in headings["detail"] and "missed" in headings["detail"]  # the false negatives, by paper (DPO: its split section numbers are joined from the text since 23 Dec 2026, so it no longer needs typography)
    text = gate.render_gate(report)
    assert "REGRESSION GATE: FAILED" in text and "[FAIL]" in text and "what to look at:" in text and "thresholds.json" in text


def _judged(report, floors):
    """`report` with every check judged again against `floors`: what run_gate returns for the same measurements under other thresholds (_check compares value >= threshold)."""
    for item in report["checks"]:
        floor = floors.get(item["group"], {}).get(item["metric"]) if isinstance(floors.get(item["group"]), dict) else None
        if floor is not None:
            item["threshold"], item["passed"] = floor, item["value"] >= floor
    report["passed"] = all(item["passed"] for item in report["checks"])
    return report


def test_the_command_line_exits_non_zero_on_a_missed_floor_and_zero_otherwise(monkeypatch, capsys, gate_report):
    # The measurements are the session's shared gate run (conftest _shipped_gate_run); this test used to compute the whole gate twice more (median 1,141 s, 2,900 s on py3.10 in CI run
    # 49115614512). The command line is still the real one: argument parsing, rendering and the exit code; only run_gate's measuring is shared.
    import copy

    strict = gate.load_thresholds()
    strict["synthetic_pdf"]["headings_f1"] = 1.01  # unreachable
    monkeypatch.setattr(gate, "run_gate", lambda *a, **k: _judged(copy.deepcopy(gate_report), strict))
    assert main(["--gate"]) == 1 and "FAILED" in capsys.readouterr().out
    monkeypatch.setattr(gate, "run_gate", lambda *a, **k: _judged(copy.deepcopy(gate_report), gate.load_thresholds()))
    assert main(["--gate"]) == 0 and "PASSED" in capsys.readouterr().out
    assert main(["--gate", "--json"]) == 0 and '"passed": true' in capsys.readouterr().out


def test_a_raised_floor_fails_only_the_check_it_names(gate_report):
    strict = gate.load_thresholds()
    strict["synthetic_pdf"]["headings_f1"] = 1.01
    report = _judged(gate_report, strict)
    assert gate.failed_checks(report) == [("synthetic_pdf", "headings_f1", check(report, "synthetic_pdf", "headings_f1")["value"], 1.01)]


def test_real_paper_scores_are_provisional_while_the_approvals_are_an_ais(shipped):
    real = shipped["real_papers"]
    assert real["status"] == "provisional" and real["human_reviewed"] is None and real["provisional"]["paper_ids"] == ["dpo", "mixtral", "chain-of-thought"]
    assert {p["review_kind"] for p in real["per_paper"]} == {"ai"} and "PROVISIONAL" in gate.render_gate(shipped)
    report = benchmark.evaluate_benchmark()
    assert report["status"] == "provisional" and "PROVISIONAL" in benchmark.render_benchmark(report) and report["human_reviewed"] is None


@pytest.fixture
def one_paper(tmp_path):
    """A copy of the benchmark holding only the Mixtral paper (fast), to approve, edit and score without touching the shipped data."""
    target = tmp_path / "benchmark"
    shutil.copytree(benchmark.BENCHMARK_DIR, target, ignore=shutil.ignore_patterns("dpo.pdf", "chain-of-thought.pdf"))
    manifest = json.loads((target / "manifest.json").read_text())
    manifest["papers"] = [p for p in manifest["papers"] if p["id"] == "mixtral"]
    (target / "manifest.json").write_text(json.dumps(manifest))
    return target


def test_only_a_humans_approval_makes_a_paper_human_reviewed_and_pending_or_unlabelled_ones_never_do(one_paper):
    annotation = one_paper / "annotations" / "mixtral.json"
    data = json.loads(annotation.read_text())
    data["review"] = {"status": "pending_review"}
    annotation.write_text(json.dumps(data))
    assert benchmark.evaluate_benchmark(one_paper / "manifest.json")["counts"]["evaluated"] == 0  # pending: not scored at all
    data["review"] = {"status": "approved", "reviewer": "Someone", "reviewed_on": "2026-11-20"}  # approved before the kind was recorded
    annotation.write_text(json.dumps(data))
    assert benchmark.review_kind(data) == "ai" and benchmark.evaluate_benchmark(one_paper / "manifest.json")["status"] == "provisional"
    benchmark.approve(annotation, "An AI", kind="ai")
    assert benchmark.evaluate_benchmark(one_paper / "manifest.json")["human_reviewed"] is None
    benchmark.approve(annotation, "A. Human Reviewer")  # the default kind is human
    report = benchmark.evaluate_benchmark(one_paper / "manifest.json")
    assert report["status"] == "human_reviewed" and report["human_reviewed"]["paper_ids"] == ["mixtral"] and report["provisional"] is None
    assert json.loads(annotation.read_text())["review"]["reviewer_kind"] == "human" and "PROVISIONAL" not in benchmark.render_benchmark(report)
    with pytest.raises(benchmark.BenchmarkError):
        benchmark.approve(annotation, "x", kind="robot")


def test_the_command_line_records_who_approved(one_paper, capsys):
    annotation = str(one_paper / "annotations" / "mixtral.json")
    assert main(["--approve", annotation, "--reviewer", "A Person", "--reviewer-kind", "ai"]) == 0
    assert json.loads(open(annotation).read())["review"]["reviewer_kind"] == "ai"
    assert main(["--approve", annotation, "--reviewer", "A Person"]) == 0 and json.loads(open(annotation).read())["review"]["reviewer_kind"] == "human"


def test_prerequisite_coverage_is_scored_once_it_is_annotated(one_paper):
    annotation = one_paper / "annotations" / "mixtral.json"
    data = json.loads(annotation.read_text())
    data["prerequisites"] = [{"concept": "Probability", "covered": False}, {"concept": "Neural Networks", "covered": False}, {"concept": "Linear Algebra", "covered": False}]
    annotation.write_text(json.dumps(data))
    report = benchmark.evaluate_benchmark(one_paper / "manifest.json")
    row = report["papers"][0]
    assert row["coverage"] is not None and {"precision", "recall", "f1", "tp", "fp", "fn"} <= set(row["coverage"]) and report["coverage"] is not None
    assert "coverage P=" in benchmark.render_benchmark(report)
