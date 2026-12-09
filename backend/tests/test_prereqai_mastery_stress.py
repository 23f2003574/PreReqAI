"""Misspecification stress testing of the mastery estimate: simulated learners whose true guess and slip differ from the model's, scored for interval coverage, false mastery and true mastery; synthetic, gated."""
import json

import pytest

from backend import mastery_model
from backend.prereqai_eval import gate, mastery_stress as ms

pytestmark = pytest.mark.prereqai
SMALL = [(0.25, 0.05), (0.50, 0.10)]


def test_the_scenarios_cover_the_required_ranges_and_differ_from_the_model_assumption():
    assert {g for g, _ in ms.SCENARIOS} == {0.25, 0.35, 0.50} and {s for _, s in ms.SCENARIOS} == {0.05, 0.10, 0.25} and len(ms.SCENARIOS) == 9
    assumed_guess, assumed_slip = mastery_model.guess_slip("medium", "Medium", 4)
    assert assumed_guess < 0.35 and any(g > assumed_guess + 0.1 for g, _ in ms.SCENARIOS) and any(s > assumed_slip for _, s in ms.SCENARIOS)  # the truth is made to differ from the assumption


def test_a_learner_run_is_reproducible_and_its_true_ability_is_known():
    first, second = ms.run_learner("partial", 0.5, 0.1, 3), ms.run_learner("partial", 0.5, 0.1, 3)
    assert first == second and 0 < first["ability"] < 1 and first["interval"][0] <= first["interval"][1]
    assert ms.run_learner("knower", 0.25, 0.05, 0)["ability"] == 1.0 and ms.run_learner("guesser", 0.25, 0.05, 0)["ability"] == 0.0
    assert ms.run_learner("learner", 0.25, 0.05, 0)["ability"] == 1.0  # it learns within the session


def test_the_report_is_reproducible_synthetic_and_carries_uncertainty():
    report = ms.evaluate(learners=12, scenarios=SMALL)
    assert report == ms.evaluate(learners=12, scenarios=SMALL) and report["synthetic"] is True and report["validated_on_real_learners"] is False and "not evidence about real learners" in report["note"]
    row = report["scenarios"]["guess=0.5,slip=0.1"]
    assert row["guess"] == 0.5 and row["slip"] == 0.1 and set(row) >= {"interval_coverage", "false_mastery_guesser", "false_mastery_partial", "true_mastery_knower", "false_early_learner", "learned_by_end"}
    for name in ("interval_coverage", "true_mastery_knower"):
        entry = row[name]
        assert entry["n"] > 0 and entry["low"] <= entry["value"] <= entry["high"]
    assert set(report["worst"]) == set(report["overall"])


def test_the_rates_are_computed_from_the_runs():
    report = ms.evaluate(learners=10, scenarios=[(0.25, 0.05)])
    runs = {k: [ms.run_learner(k, 0.25, 0.05, i) for i in range(10)] for k in ("knower", "guesser", "partial")}
    row = report["scenarios"]["guess=0.25,slip=0.05"]
    assert row["true_mastery_knower"]["value"] == round(sum(r["mastered_at"] is not None for r in runs["knower"]) / 10, 3)
    assert row["false_mastery_guesser"]["value"] == round(sum(r["mastered_at"] is not None for r in runs["guesser"]) / 10, 3)
    covered = sum(1 for r in runs["partial"] if r["interval"][0] <= r["ability"] <= r["interval"][1])
    assert row["interval_coverage"]["value"] == round(covered / 10, 3)


def test_a_well_specified_learner_is_covered_and_a_wrong_guess_rate_is_visibly_worse():
    good, bad = ms.evaluate(learners=40, scenarios=[(0.25, 0.05)]), ms.evaluate(learners=40, scenarios=[(0.50, 0.05)])
    assert good["overall"]["interval_coverage"]["value"] >= bad["overall"]["interval_coverage"]["value"]
    assert bad["overall"]["false_mastery_partial"]["value"] >= good["overall"]["false_mastery_partial"]["value"]


def _report(**worse):
    cell = lambda value: {"value": value, "n": 100, "low": value, "high": value}
    names = ("interval_coverage", "false_mastery_guesser", "false_mastery_partial", "true_mastery_knower", "false_early_learner", "learned_by_end")
    base = {"interval_coverage": 0.96, "false_mastery_guesser": 0.0, "false_mastery_partial": 0.0, "true_mastery_knower": 0.9, "false_early_learner": 0.0, "learned_by_end": 0.5}
    base.update(worse)
    return {"learners_per_cell": 100, "scenarios": {"guess=0.5,slip=0.1": {n: cell(base[n]) for n in names}}, "overall": {n: cell(base[n]) for n in names}, "worst": dict(base)}


def test_the_gate_evaluates_the_declared_floors_and_fails_when_one_is_violated():
    floors = gate.load_thresholds()["mastery_misspecification"]
    passing, failing = [], []
    gate.mastery_stress_checks(passing, floors, _report())
    gate.mastery_stress_checks(failing, floors, _report(false_mastery_partial=0.4, interval_coverage=0.5))
    assert len(passing) == len(floors) and all(c["passed"] for c in passing) and all(c["n"] for c in passing) and all("SYNTHETIC" in c["detail"] for c in passing)
    assert {c["metric"] for c in failing if not c["passed"]} == {"overall_no_false_mastery_partial", "worst_no_false_mastery_partial", "overall_interval_coverage", "worst_interval_coverage"}
    assert gate.mastery_stress_checks([], {}, _report()) is not None  # no floor configured, no check


def test_the_command_line_prints_the_synthetic_stress_report(capsys):
    from backend.prereqai_eval import __main__ as cli

    assert cli.main(["--stress"]) == 0
    out = capsys.readouterr().out
    assert "guess=0.5,slip=0.25" in out and "not evidence about real learners" in out
