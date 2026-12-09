"""The mastery posterior averages over uncertainty in guess and slip: wrong nominal parameters widen the interval instead of shifting it (synthetic learners only)."""
import random

import pytest

from backend import mastery_model as mm
from backend.prereqai_eval import mastery_stress

pytestmark = pytest.mark.prereqai


def items(rights, guess=0.25, slip=0.10):
    return [(right, guess, slip, 1.0) for right in rights]


def test_default_posterior_is_unchanged_and_robust_is_opt_in():
    data = items([True, True, False, True, True, True])
    nominal = mm.ability_posterior(data)
    assert nominal == mm.ability_posterior(data, robust=False)
    robust = mm.ability_posterior(data, robust=True)
    assert robust["high"] - robust["low"] >= nominal["high"] - nominal["low"] - 1e-9 and robust["low"] <= nominal["low"] + 1e-9


def test_robust_interval_is_wider_than_nominal_when_the_data_could_be_guessing():
    data = items([True, False, True, True, False, True, False, True])
    nominal, robust = mm.ability_posterior(data), mm.ability_posterior(data, robust=True)
    assert robust["mean"] < nominal["mean"]  # a guesser's streak no longer reads as ability, because a higher guess rate is plausible
    assert robust["high"] - robust["low"] > nominal["high"] - nominal["low"]


def test_sparse_history_stays_wide_and_the_mean_stays_inside_the_interval():
    for answers in ([], [True], [False], [True, True]):
        post = mm.ability_posterior(items(answers), robust=True)
        assert post["low"] <= post["mean"] <= post["high"]
        if len(answers) <= 1:
            assert post["high"] - post["low"] > 0.7


def test_estimate_reports_the_robust_interval_for_every_confidence_and_difficulty():
    for confidence in ("low", "medium", "high"):
        for difficulty in ("Easy", "Medium", "Hard"):
            result = mm.estimate([(True, confidence, f"q{n}") for n in range(1, 5)], difficulties={f"q{n}": difficulty for n in range(1, 5)})
            assert 0.0 <= result["low"] <= result["p"] <= result["high"] <= 1.0


def test_a_correct_run_still_reaches_mastery_and_a_pure_guesser_does_not():
    from datetime import datetime, timedelta, timezone

    start = datetime(2026, 11, 1, tzinfo=timezone.utc)
    times = [start + timedelta(days=n) for n in range(8)]
    knower = mm.estimate([(True, "medium", f"q{n % 6 + 1}") for n in range(8)], times)
    assert knower["mastered"] and knower["low"] > 0.4  # the robust interval is honest about parameter uncertainty, so eight right answers give a lower bound near 0.46
    rng = random.Random(7)
    guesser = mm.estimate([(rng.random() < 0.5, "medium", f"q{n % 6 + 1}") for n in range(8)], times)
    assert not guesser["mastered"]


@pytest.mark.parametrize("guess,slip", [(0.35, 0.10), (0.50, 0.05), (0.50, 0.25)])
def test_interval_coverage_holds_under_a_wrong_guess_rate(guess, slip):
    """Synthetic partial learners with a TRUE guess rate up to twice the model's: the 90% interval still covers the true ability at least 85% of the time (it was 73% at guess 0.5 before robust)."""
    report = mastery_stress.evaluate(learners=40, scenarios=[(guess, slip)])
    assert report["synthetic"] is True and report["validated_on_real_learners"] is False
    assert report["overall"]["interval_coverage"]["value"] >= 0.85
    assert report["overall"]["false_mastery_guesser"]["value"] <= 0.06  # false-mastery standard not relaxed


def test_the_shipped_stress_floors_were_raised_not_lowered():
    from backend.prereqai_eval import gate

    floors = gate.load_thresholds()["mastery_misspecification"]
    assert floors["overall_interval_coverage"] >= 0.90 and floors["worst_interval_coverage"] >= 0.85
    assert floors["overall_no_false_mastery_guesser"] >= 0.97 and floors["worst_no_false_mastery_partial"] >= 0.75
