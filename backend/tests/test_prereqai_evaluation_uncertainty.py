"""Sample sizes, seeded bootstrap intervals, label provenance and low-power flags for the gate's scores; the hard floors are untouched."""
import json
from pathlib import Path

import pytest

from backend.prereqai_eval import gate, uncertainty

pytestmark = pytest.mark.prereqai


def check(group, metric, value, floor):
    return {"group": group, "metric": metric, "value": value, "threshold": floor, "passed": value >= floor, "detail": ""}


def test_the_bootstrap_interval_of_half_of_a_hundred_is_about_plus_minus_ten_points():
    low, high = uncertainty.bootstrap_interval(50, 100, seed=1)
    assert 0.38 <= low <= 0.42 and 0.58 <= high <= 0.62


def test_the_wilson_interval_matches_the_known_values():
    low, high = uncertainty.wilson_interval(0, 10)
    assert low == 0.0 and abs(high - 0.2775) < 0.001
    low, high = uncertainty.wilson_interval(10, 10)
    assert abs(high - 1.0) < 1e-9 and abs(low - 0.7225) < 0.001
    low, high = uncertainty.wilson_interval(50, 100)
    assert abs(low - 0.4038) < 0.001 and abs(high - 0.5962) < 0.001


def test_the_same_seed_gives_the_same_interval_and_another_seed_a_different_one():
    assert uncertainty.bootstrap_interval(7, 20, seed=5) == uncertainty.bootstrap_interval(7, 20, seed=5)
    assert uncertainty.bootstrap_interval(7, 20, seed=5) != uncertainty.bootstrap_interval(7, 20, seed=6)
    assert uncertainty.interval(0.35, 20, "g", "m") == uncertainty.interval(0.35, 20, "g", "m")  # the per-metric seed does not depend on order


def test_empty_and_degenerate_samples():
    assert uncertainty.bootstrap_interval(0, 0) is None and uncertainty.wilson_interval(0, 0) is None
    assert uncertainty.interval(0.5, 0) == {"n": None} and uncertainty.interval(0.5, None) == {"n": None}
    spread = uncertainty.interval(1.0, 5, "g", "m")
    assert spread["bootstrap"] == [1.0, 1.0] and spread["low"] < 0.6  # the bootstrap collapses at 1.0, the Wilson interval does not: the wider one is used


def test_a_small_sample_is_low_power_even_far_from_its_floor():
    checks = [check("retrieval_real", "hybrid_recall:dpo", 0.833, 0.1)]
    flagged = uncertainty.annotate(checks, {("retrieval_real", "hybrid_recall:dpo"): 6})
    entry = checks[0]["uncertainty"]
    assert flagged == [("retrieval_real", "hybrid_recall:dpo")] and entry["low_power"] and "only 6 items" in entry["low_power_reasons"][0] and "floor_within_noise" not in entry


def test_a_floor_inside_the_interval_is_flagged_and_one_far_below_it_is_not():
    near, far = check("g", "near", 0.92, 0.90), check("g", "far", 0.92, 0.50)
    uncertainty.annotate([near, far], {("g", "near"): 400, ("g", "far"): 400})
    assert near["uncertainty"]["floor_within_noise"] and near["uncertainty"]["low_power"]
    assert "low_power" not in far["uncertainty"] and far["uncertainty"]["n"] == 400


def test_an_unrecorded_sample_size_is_flagged_not_assumed():
    checks = [check("text_fixtures", "concepts_precision", 0.99, 0.95)]
    assert uncertainty.annotate(checks, {}) == [("text_fixtures", "concepts_precision")]
    assert "not recorded" in checks[0]["uncertainty"]["low_power_reasons"][0] and checks[0]["uncertainty"]["n"] is None


def test_counts_and_means_are_not_given_a_rate_interval():
    checks = [check("retrieval_real", "questions", 36.0, 30.0), check("retrieval_real", "hybrid_mrr", 0.64, 0.61)]
    uncertainty.annotate(checks, {("retrieval_real", "hybrid_mrr"): 36}, {("retrieval_real", "hybrid_mrr"): "a mean of per-question values"})
    assert checks[0]["uncertainty"]["kind"] == "count" and checks[1]["uncertainty"]["kind"] == "not_a_rate" and "low" not in checks[1]["uncertainty"]


def test_every_check_carries_provenance_and_never_claims_real_learner_validation():
    checks = [check(group, "m", 0.9, 0.5) for group in uncertainty.PROVENANCE] + [check("brand_new_group", "m", 0.9, 0.5)]
    uncertainty.annotate(checks, {})
    assert all(c["uncertainty"]["validated_on_real_learners"] is False and c["uncertainty"]["provenance"] for c in checks)
    assert checks[-1]["uncertainty"]["provenance"] == "unrecorded"
    assert "AI assistant" in checks[0]["uncertainty"]["provenance"] or "synthetic" in checks[0]["uncertainty"]["provenance"]


def test_the_rendered_report_names_sizes_intervals_low_power_provenance_and_the_validity_limit():
    checks = [check("prerequisites_real", "precision", 0.689, 0.66)]
    uncertainty.annotate(checks, {("prerequisites_real", "precision"): 45})
    text = "\n".join(uncertainty.render(checks))
    assert "n=45" in text and "LOW-POWER" in text and "label provenance" in text and "AI assistant" in text and "not validated on real learners" in text.replace("No score here is validated on real learners", "not validated on real learners")


def test_the_gate_report_gains_uncertainty_without_changing_a_floor_or_a_verdict():
    before = json.loads(Path(gate.THRESHOLDS).read_text())
    checks = [check("prerequisites_real", "precision", 0.689, 0.66), check("prerequisites_real", "recall", 0.838, 0.81)]
    flagged = gate.uncertainty_annotation(checks, None, {"tp": 31, "fp": 14, "fn": 6}, before)
    assert checks[0]["uncertainty"]["n"] == 45 and checks[1]["uncertainty"]["n"] == 37 and flagged
    assert [c["passed"] for c in checks] == [True, True] and [c["threshold"] for c in checks] == [0.66, 0.81]
    assert json.loads(Path(gate.THRESHOLDS).read_text()) == before
    report = {"passed": True, "checks": checks, "real_papers": {"status": "provisional", "per_paper": []}}
    assert "95% interval" in gate.render_gate(report) and "REGRESSION GATE: PASSED" in gate.render_gate(report)


def test_mastery_and_retrieval_sizes_come_from_the_reports():
    checks = [check("mastery_simulation", "true_mastery_knower", 0.985, 0.95), check("retrieval_real", "hybrid_recall_at_k", 0.806, 0.78), check("retrieval_real", "hybrid_mrr", 0.64, 0.61)]
    gate.uncertainty_annotation(checks, {"questions": 36}, None, {})
    assert checks[0]["uncertainty"]["n"] == 400 and checks[1]["uncertainty"]["n"] == 36 and checks[2]["uncertainty"]["kind"] == "not_a_rate"
