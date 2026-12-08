"""Stated confidence cannot buy mastery: identical correctness gives an identical verdict, and an always-"high" guesser is not mastered."""
import random

import pytest

from backend import mastery_model as m
from backend.prereqai_eval import mastery_sim as sim

pytestmark = pytest.mark.prereqai


def _verdict(flags, confidence):
    return m.estimate([(ok, confidence, f"q{n % 3}") for n, ok in enumerate(flags)])


@pytest.mark.parametrize("flags", [[True] * 4, [True] * 6, [True] * 8, [True, True, True, True, True, True, True, True, True, True]])
def test_all_correct_histories_give_the_same_verdict_and_estimate_at_every_confidence(flags):
    results = [_verdict(flags, c) for c in ("low", "medium", "high")]
    assert len({r["mastered"] for r in results}) == 1 and len({(r["p"], r["low"], r["high"], r["p_knows"]) for r in results}) == 1


def test_four_right_answers_are_not_mastery_at_high_confidence_either():
    assert _verdict([True] * 4, "high")["mastered"] is False and _verdict([True] * 6, "low")["mastered"] is True


def test_a_confident_wrong_answer_can_only_lower_the_estimate():
    base = [True] * 6
    assert _verdict(base + [False], "high")["p_knows"] <= _verdict(base + [False], "low")["p_knows"] < _verdict(base, "medium")["p_knows"]


def test_changing_confidence_on_right_answers_never_changes_a_history_with_misses():
    flags = [True, False, True, True, True, True, True, True]
    mixed = [(ok, "high" if ok else "medium", f"q{n % 3}") for n, ok in enumerate(flags)]
    plain = [(ok, "low" if ok else "medium", f"q{n % 3}") for n, ok in enumerate(flags)]
    assert m.estimate(mixed) == m.estimate(plain)


def test_the_always_high_guesser_is_almost_never_mastered_and_a_genuine_knower_still_is():
    rng, learners, days = random.Random(5), 400, 30
    guessers = knowers = 0
    for kind, chance in (("guess", 0.25), ("know", 0.95)):
        for _ in range(learners):
            answers, times = [], []
            for n in range(days):
                answers.append((rng.random() < chance, "high" if kind == "guess" else "medium", f"q{n % 3}"))
                times.append(sim.START + sim.timedelta(days=n))
                if m.estimate(answers, times)["mastered"]:
                    guessers, knowers = guessers + (kind == "guess"), knowers + (kind == "know")
                    break
    assert guessers / learners <= 0.02 and knowers / learners >= 0.95, (guessers, knowers)
