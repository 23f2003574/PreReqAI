"""The regression gate's statistical basis: paired exact comparison with recorded per-question outcomes, a sample size on every metric, and floors that are only ever raised."""
import json
from pathlib import Path

import pytest

from backend.prereqai_eval import gate, uncertainty

pytestmark = pytest.mark.prereqai
FIXTURES = Path(gate.__file__).resolve().parent / "fixtures"
BASE = json.loads((FIXTURES / "baseline_outcomes.json").read_text(encoding="utf-8"))["groups"]["retrieval_real"]


def _run(outcomes, group="main"):
    checks = []
    gate.paired_outcome_check(checks, group, outcomes)
    return checks[0]


def _degrade(group, count):
    outcomes = dict(BASE[group]["outcomes"])
    for identifier in [i for i, hit in outcomes.items() if hit][:count]:
        outcomes[identifier] = False
    return outcomes


def test_the_baseline_records_every_question_with_its_outcome():
    assert len(BASE["main"]["outcomes"]) == 36 and len(BASE["blinded"]["outcomes"]) == 24
    assert all(isinstance(hit, bool) for group in BASE.values() for hit in group["outcomes"].values())


def test_losing_three_of_36_questions_fails_the_gate_even_though_the_exact_test_alone_would_not():
    check = _run(_degrade("main", 3))
    assert check["passed"] is False and check["paired"]["lost"] and len(check["paired"]["lost"]) == 3 and check["n"] == 36
    assert check["paired"]["p_one_sided"] > gate.ALPHA  # reported honestly: three lost questions are not "significant" by themselves


def test_the_unchanged_run_and_noise_level_swaps_pass():
    assert _run(dict(BASE["main"]["outcomes"]))["passed"] is True
    one_lost = _degrade("main", 1)
    assert _run(one_lost)["passed"] is True  # one question lost: within the tolerance, still reported
    swapped = _degrade("main", 2)
    for identifier in [i for i, hit in BASE["main"]["outcomes"].items() if not hit][:2]:
        swapped[identifier] = True  # two lost, two gained: net zero
    assert _run(swapped)["passed"] is True
    assert _run({k: True for k in BASE["main"]["outcomes"]})["passed"] is True  # improvements never fail


def test_a_removed_question_counts_as_lost():
    outcomes = dict(BASE["main"]["outcomes"])
    for identifier in [i for i, hit in outcomes.items() if hit][:3]:
        del outcomes[identifier]
    assert _run(outcomes)["passed"] is False


def test_a_large_one_sided_loss_fails_by_the_exact_test():
    assert _run(_degrade("main", 6))["passed"] is False
    assert uncertainty.mcnemar_exact(6, 0)["p_one_sided"] == 0.0156 and uncertainty.mcnemar_exact(0, 0)["p_one_sided"] == 1.0
    assert uncertainty.mcnemar_exact(3, 0) == {"discordant": 3, "p_one_sided": 0.125, "p_two_sided": 0.25}
    assert uncertainty.mcnemar_exact(5, 5)["p_two_sided"] == 1.0


def test_the_blinded_group_is_paired_too():
    assert _run(_degrade("blinded", 3), "blinded")["passed"] is False and _run(dict(BASE["blinded"]["outcomes"]), "blinded")["passed"] is True


def test_a_missing_baseline_fails_rather_than_passing_silently():
    assert gate.paired_outcome_check([], "nope", {}) is None


def test_the_floors_are_raised_never_silently_weakened():
    ratchet = json.loads((FIXTURES / "floor_ratchet.json").read_text(encoding="utf-8"))
    current = gate.load_thresholds()

    def walk(old, new, path):
        for key, value in old.items():
            if isinstance(value, dict):
                yield from walk(value, new.get(key, {}), f"{path}{key}.")
            elif isinstance(value, (int, float)):
                yield f"{path}{key}", value, new.get(key)

    weakened = [(name, old, new) for name, old, new in walk(ratchet["floors"], current, "") if (new is None or new < old) and name not in ratchet["justified_decreases"]]
    assert weakened == [], weakened
    assert current["retrieval_real"]["hybrid_recall_by_paper"]["dpo"] >= 0.80  # was 0.45 against a measured 0.83


def test_every_check_of_a_run_reports_its_sample_size_or_why_it_has_none():
    checks = []
    gate._check(checks, "g", "a", 0.5, 0.4, n=10)
    gate._check(checks, "g", "b", 1.0, 1.0)
    gate.uncertainty.annotate(checks, {})
    assert checks[0]["uncertainty"]["n"] == 10 and checks[1]["uncertainty"]["n_note"] == gate.STRUCTURAL


def test_a_small_sample_reports_a_wide_interval_and_low_power():
    checks = []
    gate._check(checks, "g", "small", 0.9, 0.5, n=10)
    gate.uncertainty.annotate(checks, {})
    entry = checks[0]["uncertainty"]
    assert entry["low_power"] is True and entry["high"] - entry["low"] > 0.2 and entry["n"] == 10
