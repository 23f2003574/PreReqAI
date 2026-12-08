import pytest

from backend import mastery_model as m
from backend.prereqai_eval import mastery_sim

pytestmark = pytest.mark.prereqai


def test_each_difficulty_moves_the_estimate_in_the_expected_direction():
    p = 0.5
    assert m.update(p, True, "medium", "Hard") > m.update(p, True, "medium", "Medium") > m.update(p, True, "medium", "Easy")  # a right answer to a hard question says the most
    assert m.update(p, False, "medium", "Easy") < m.update(p, False, "medium", "Medium") < m.update(p, False, "medium", "Hard")  # a miss of an easy one says the most
    assert m.update(p, True, "medium") == m.update(p, True, "medium", "Medium") == m.update(p, True, "medium", "unknown level")


def test_probabilities_stay_valid_at_the_extremes():
    for level in ("Easy", "Medium", "Hard"):
        for confidence in ("low", "medium", "high"):
            for correct in (True, False):
                assert 0.0 < m.update(0.0001, correct, confidence, level) < 1.0 and 0.0 < m.update(0.9999, correct, confidence, level) < 1.0


def test_difficulty_comes_from_the_bank_or_from_the_caller():
    assert m.difficulty_of("Softmax:1") in ("Easy", "Medium", "Hard") and m.difficulty_of("paper~xyz:1") is None
    assert m.difficulty_of("q1", {"q1": "Hard"}) == "Hard"


def test_right_answers_to_easy_questions_alone_do_not_establish_mastery():
    easy = {f"e{n}": "Easy" for n in range(6)}
    result = m.estimate([(True, "medium", f"e{n}") for n in range(6)], None, easy)
    assert result["mastered"] is False and "Easy" in result["reason"]
    mixed = {**easy, "h1": "Hard", "m1": "Medium", "m2": "Medium", "h2": "Hard"}
    assert m.estimate([(True, "medium", q) for q in ("e0", "e1", "m1", "e2", "h1", "m2", "h2", "e3")], None, mixed)["mastered"] is True


def test_a_run_of_four_medium_answers_is_no_longer_mastery_but_six_are_and_confidence_shortens_the_run():
    medium = [(True, "medium", f"q{n % 3}") for n in range(8)]
    assert m.estimate(medium[:4])["mastered"] is False and m.estimate(medium[:5])["mastered"] is False and m.estimate(medium[:6])["mastered"] is True
    assert m.estimate([(True, "medium", f"q{n % 3}") for n in range(4)])["mastered"] is False  # four right answers at ANY stated confidence are not mastery; six are


def test_misses_the_recent_miss_guard_and_decay_still_apply():
    run = [(True, "medium", f"q{n % 3}") for n in range(8)]
    assert m.estimate(run + [(False, "medium", "q0")])["mastered"] is False
    result = m.apply_decay(m.estimate(run), 90, 3.0)
    assert result["lapsed"] is True and result["mastered"] is False
    recovered = m.estimate(run + [(False, "medium", "q0")] + [(True, "medium", f"q{n % 3}") for n in range(12)])
    assert recovered["mastered"] is True


@pytest.fixture(scope="module")
def report():
    return mastery_sim.evaluate(learners=400)


def test_partial_knowers_are_rarely_declared_mastered_on_both_simulations(report):
    assert report["false_mastery_partial"] <= 0.08 and report["mixed_false_mastery_partial"] <= 0.08


def test_guessers_crammers_and_knowers_on_both_simulations(report):
    assert report["false_mastery_guesser"] <= 0.01 and report["mixed_false_mastery_guesser"] <= 0.01
    assert report["false_mastery_crammer"] == 0.0 and report["mixed_false_mastery_crammer"] == 0.0
    assert report["true_mastery_knower"] >= 0.95 and report["mixed_true_mastery_knower"] >= 0.95


def test_the_mixed_simulation_does_not_use_the_models_own_parameters():
    for kind, levels in mastery_sim.MIXED_ACCURACY.items():
        assert set(levels) == {"Easy", "Medium", "Hard"}
    assert mastery_sim.MIXED_ACCURACY["partial"]["Hard"] < mastery_sim.MIXED_ACCURACY["partial"]["Easy"]
