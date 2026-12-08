"""The calibration harness: it scores predictions correctly, prefers the parameters that generated the data over perturbed ones, copes with sparse and censored histories, reads exported profiles and refuses to claim predictive
validity without real answers in numbers."""
import json
import math

import pytest

from backend import mastery_model as mm
from backend.prereqai_eval import calibration as cal
from backend.prereqai_eval.__main__ import main

pytestmark = pytest.mark.prereqai
TRUE = cal.Params(prior=0.3, learn=0.15, guess_scale=1.0, slip_scale=1.0)


@pytest.fixture(scope="module")
def cohort():
    return cal.simulate(TRUE, learners=300, answers=20, seed=11)


def test_the_replay_update_is_the_production_update_for_the_production_parameters():
    for knows in (0.05, 0.3, 0.9):
        for correct in (True, False):
            for confidence in ("low", "medium", "high"):
                for difficulty in ("Easy", "Medium", "Hard"):
                    assert math.isclose(cal.update(knows, correct, confidence, difficulty), mm.update(knows, correct, confidence, difficulty), rel_tol=1e-12), (knows, correct, confidence, difficulty)


def test_the_scores_of_known_predictions():
    result = cal.scores([(0.8, 1), (0.8, 1), (0.8, 1), (0.8, 0), (0.2, 0)])
    assert result["n"] == 5 and math.isclose(result["brier"], (3 * 0.04 + 0.64 + 0.04) / 5, abs_tol=1e-4)
    assert math.isclose(result["log_loss"], -(3 * math.log(0.8) + math.log(0.2) + math.log(0.8)) / 5, abs_tol=1e-4)
    low = next(b for b in result["bins"] if b["low"] == 0.2 or b["mean_predicted"] == 0.2)
    top = next(b for b in result["bins"] if b["mean_predicted"] == 0.8)
    assert low["observed"] == 0.0 and top["n"] == 4 and top["observed"] == 0.75
    assert math.isclose(result["ece"], 4 / 5 * abs(0.8 - 0.75) + 1 / 5 * abs(0.2 - 0.0), abs_tol=1e-4)


def test_a_perfectly_calibrated_prediction_has_no_calibration_error_and_a_certain_wrong_one_is_punished():
    assert cal.scores([(0.5, 1), (0.5, 0)])["ece"] == 0.0
    assert cal.scores([(1.0, 0)])["log_loss"] > 10 and cal.scores([(0.0, 1)])["log_loss"] > 10  # clipped, finite


def test_no_pairs_gives_no_scores():
    assert cal.scores([]) == {"n": 0, "log_loss": None, "brier": None, "ece": None, "bins": []}
    assert cal.replay([]) == [] and cal.replay([[]]) == []


def test_the_true_parameters_beat_deliberately_perturbed_ones(cohort):
    ranked = cal.compare(cohort, {"true": TRUE, "guess x3": cal.Params(0.3, 0.15, 3.0, 1.0), "slip x4": cal.Params(0.3, 0.15, 1.0, 4.0), "never learns": cal.Params(0.3, 0.0), "learns at once": cal.Params(0.3, 0.9),
                                  "prior 0.9": cal.Params(0.9, 0.15)})
    names = list(ranked)
    assert names[0] == "true" and ranked["true"]["log_loss"] < min(ranked[n]["log_loss"] for n in names[1:]) - 0.002
    assert ranked["true"]["brier"] < min(ranked[n]["brier"] for n in names[1:])


def test_the_true_parameters_are_well_calibrated_and_wrong_ones_are_not(cohort):
    good, bad = cal.scores(cal.replay(cohort, TRUE)), cal.scores(cal.replay(cohort, cal.Params(0.3, 0.0, 3.0, 4.0)))
    assert good["ece"] < 0.03 < bad["ece"]


def test_a_grid_search_recovers_the_generating_learning_rate_and_scales(cohort):
    best, result = cal.fit_grid(cohort)
    assert best.learn == 0.15 and best.guess_scale == 1.0 and best.slip_scale == 1.0 and result["n"] == 6000


def test_the_grid_search_finds_a_different_truth_when_the_data_come_from_one():
    other = cal.Params(0.3, 0.5, 2.0, 0.5)
    best, _ = cal.fit_grid(cal.simulate(other, learners=300, answers=20, seed=3))
    assert (best.learn, best.guess_scale, best.slip_scale) == (0.5, 2.0, 0.5)


def test_simulation_is_deterministic_for_a_seed_and_differs_between_seeds():
    assert cal.simulate(TRUE, 5, 4, seed=1) == cal.simulate(TRUE, 5, 4, seed=1) and cal.simulate(TRUE, 5, 4, seed=1) != cal.simulate(TRUE, 5, 4, seed=2)


def test_censored_outcomes_are_skipped_without_updating_the_state():
    answers = [{"correct": True, "confidence": "high"}, {"correct": None, "confidence": "high"}, {"correct": False, "confidence": "low"}]
    with_gap = cal.replay([answers])
    without = cal.replay([[answers[0], answers[2]]])
    assert with_gap == without and len(with_gap) == 2
    report = cal.evaluate([answers], "simulated")
    assert report["censored_answers"] == 1 and report["scored_answers"] == 2


def test_sparse_histories_are_scored_from_the_prior_and_an_empty_one_adds_nothing():
    pairs = cal.replay([[{"correct": True}], [], [{"correct": False}]])
    assert len(pairs) == 2 and pairs[0][0] == pairs[1][0]  # both first answers are predicted from the prior alone


def test_simulated_answers_never_claim_predictive_validity_however_many(cohort):
    report = cal.evaluate(cohort, "simulated")
    assert report["validity"]["predictive_validity_claimed"] is False and "simulated" in report["validity"]["refused_because"][0]
    assert report["source"] == "simulated" and report["scored_answers"] == 6000 and len(report["data_digest"]) == 16


def test_a_small_real_data_set_is_refused_and_a_large_one_may_be_claimed(cohort):
    small = cal.evaluate(cohort[:5], "real")
    assert small["validity"]["predictive_validity_claimed"] is False and any("under the" in r for r in small["validity"]["refused_because"])
    big = cal.evaluate(cohort, "real")  # the harness takes the caller's word for the source: only real exports are labelled real by the command line
    assert big["validity"] == {"predictive_validity_claimed": True, "refused_because": []}


def entry(concept, history):
    return {"concept": concept, "graded_attempts": len(history.split()), "graded_correct": sum(c.startswith("1") for c in history.split()), "graded_streak": 0, "graded_history": history.split()}


def test_exported_profiles_are_replayed_per_concept_and_unreadable_ones_are_skipped(tmp_path):
    good = tmp_path / "p.json"
    good.write_text(json.dumps({"format": "prereqai-learner-profile", "quiz": {"Softmax:1": entry("Softmax", "0m@2026-11-01T10:00:00Z 1m@2026-11-02T10:00:00Z 1h@2026-11-03T10:00:00Z"),
                                                                              "Softmax:2": entry("Softmax", "1m@2026-11-01T11:00:00Z"), "Gradient:1": entry("Gradient", "1m 0l")}}))
    (tmp_path / "bad.json").write_text("{not json")
    (tmp_path / "empty.json").write_text(json.dumps({"quiz": {}}))
    learners = cal.load_profiles([good, tmp_path / "bad.json", tmp_path / "empty.json", tmp_path / "missing.json"])
    sizes = sorted(len(h) for h in learners)
    assert sizes == [2, 4]
    softmax = next(h for h in learners if len(h) == 4)
    assert [a["correct"] for a in softmax] == [False, True, True, True]  # in time order across the concept's questions


def test_the_command_line_reports_and_says_it_is_not_a_validation(capsys):
    assert main(["--calibration"]) == 0
    out = capsys.readouterr().out
    assert "MASTERY CALIBRATION (simulated answers)" in out and "NOT claimed" in out and "log loss" in out and "reliability" in out
    assert main(["--calibration", "--json"]) == 0 and json.loads(capsys.readouterr().out)["validity"]["predictive_validity_claimed"] is False


def test_the_production_thresholds_are_not_touched_by_the_harness():
    assert (mm.MASTERED_P, mm.MASTERED_LOWER, mm.MIN_ANSWERS, mm.PRIOR, mm.LEARN) == (0.95, 0.85, 4, 0.30, 0.15)
