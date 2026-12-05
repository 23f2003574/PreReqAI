"""The mastery interval is the exact posterior of a declared model (ability on a grid, per-answer guess and slip, tempered repeats); coverage is SIMULATED under that model, not measured on real learners."""
import random

import pytest

from backend import mastery_model as m

pytestmark = pytest.mark.prereqai
G, S = m.guess_slip("medium", "Medium", 4.0)


def _simulate(sampler, n, learners=2000, seed=7):
    rng, covered = random.Random(seed), 0
    for _ in range(learners):
        theta = sampler(rng)
        items = [(rng.random() < theta * (1 - S) + (1 - theta) * G, G, S, 1.0) for _ in range(n)]
        post = m.ability_posterior(items)
        covered += post["low"] <= theta <= post["high"]
    return covered / learners


def test_zero_and_one_answer_are_distinct_states_and_evidence_narrows_the_interval():
    zero, one, four = (m.ability_posterior([(True, G, S, 1.0)] * n) for n in (0, 1, 4))
    assert zero["mean"] == pytest.approx(0.5, abs=1e-3) and zero["evidence"] == 0
    assert zero["mean"] != one["mean"] and (zero["high"] - zero["low"]) > (one["high"] - one["low"]) > (four["high"] - four["low"])
    assert one["low"] < 0.2  # one right answer never makes a narrow interval near the top


def test_a_repeated_question_counts_less_than_independent_questions():
    repeated = m.estimate([(True, "medium", "Attention:1")] * 4, difficulties={})["posterior"]
    independent = m.estimate([(True, "medium", f"Attention:{n}") for n in range(1, 5)], difficulties={})["posterior"]
    assert repeated["evidence"] < independent["evidence"] and repeated["mean"] < independent["mean"]


def test_coverage_of_the_90_percent_interval_under_the_declared_prior_is_between_086_and_094():
    for n in (3, 6, 12, 20):
        assert 0.86 <= _simulate(lambda rng: rng.random(), n) <= 0.94, n


@pytest.mark.parametrize("name,low,high,floor", [("guesser", 0.0, 0.15, 0.70), ("partial", 0.35, 0.65, 0.86), ("knower", 0.85, 1.0, 0.70), ("crammer", 0.85, 1.0, 0.70)])
def test_class_conditional_coverage_is_reported_and_bounded(name, low, high, floor):
    """A learner near the edge of [0, 1] is under-covered by an equal-tailed interval under a uniform prior (known, documented): the floors are what the model actually delivers, they are not 0.90."""
    coverage = _simulate(lambda rng: rng.uniform(low, high), 8, learners=2000)
    assert floor <= coverage <= 0.99, (name, coverage)


def test_mastery_needs_the_posterior_not_only_the_answer_count():
    four = m.estimate([(True, "high", f"Attention:{n}") for n in (1, 2, 3, 4)], difficulties={})
    assert four["p_mastered_ability"] < 0.6  # four right answers are not a high-ability posterior on their own
    assert m.estimate([(False, "high", "Attention:1")] * 2 + [(True, "high", "Attention:2")] * 4, difficulties={})["mastered"] is False
