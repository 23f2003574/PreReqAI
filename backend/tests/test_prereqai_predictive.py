"""Predictive validation: chronological replay, no leakage from future answers, provenance that cannot overclaim, malformed logs refused."""
import copy
import json

import pytest

from backend.prereqai_eval import __main__ as cli, predictive

pytestmark = pytest.mark.prereqai


def test_simulated_log_is_labelled_synthetic_and_the_model_beats_the_half_baseline():
    report = predictive.evaluate(predictive.simulate())
    assert report["provenance"] == "synthetic" and report["validated_on_real_learners"] is False and "SIMULATED" in report["note"]
    assert report["model"]["brier"] < report["baseline_half"]["brier"] and report["model"]["answers"] == 40 * 12
    assert predictive.evaluate(predictive.simulate()) == report  # reproducible


def test_known_probabilities_are_recovered_by_the_reliability_table():
    big = predictive.evaluate(predictive.simulate(learners=120, answers=20, seed=3))
    heavy = [r for r in big["reliability"] if r["answers"] >= 200]
    assert heavy and all(abs(r["mean_predicted"] - r["observed"]) < 0.12 for r in heavy)


def test_a_future_answer_cannot_change_an_earlier_prediction():
    log = predictive.simulate(learners=3, answers=8)
    base = predictive.predictions(log["events"])
    altered = copy.deepcopy(log)
    last = [i for i, e in enumerate(altered["events"]) if e["learner"] == "sim0"][-1]
    altered["events"][last]["correct"] = not altered["events"][last]["correct"]
    other = predictive.predictions(altered["events"])
    first_seven = [row for row in base if row[0] == "sim0"][:7]
    assert first_seven == [row for row in other if row[0] == "sim0"][:7]


def test_replay_is_chronological_whatever_the_file_order():
    log = predictive.simulate(learners=2, answers=6)
    shuffled = copy.deepcopy(log)
    shuffled["events"].reverse()
    assert sorted(predictive.predictions(log["events"])) == sorted(predictive.predictions(shuffled["events"]))


def test_a_real_claim_needs_evidence_and_enough_learners():
    log = predictive.simulate(learners=40, answers=12)
    small = predictive.simulate(learners=5, answers=12)
    for source, provenance, evidence in ((log, "real", ""), (small, "real", "consent form 12"), (log, "unknown", "x")):
        report = predictive.evaluate({**source, "provenance": provenance, "provenance_evidence": evidence})
        assert report["validated_on_real_learners"] is False and report["provenance"] == "unknown"
    big = predictive.simulate(learners=predictive.MIN_REAL_LEARNERS, answers=10)
    assert predictive.evaluate({**big, "provenance": "real", "provenance_evidence": "study 7", "consent": {"statement": "consent form 7 signed", "recorded_on": "2026-12-01"}})["validated_on_real_learners"] is True
    assert predictive.evaluate({k: v for k, v in log.items() if k != "provenance"})["provenance"] == "unknown"


@pytest.mark.parametrize("bad", [None, {}, {"format": "other"}, {"format": predictive.FORMAT, "version": 9, "events": [1]}, {"format": predictive.FORMAT, "version": 1, "events": []},
                                 {"format": predictive.FORMAT, "version": 1, "events": [{"learner": "a"}]}, {"format": predictive.FORMAT, "version": 1, "events": [{"learner": "a", "concept": "c", "question_id": "q", "correct": "yes"}]},
                                 {"format": predictive.FORMAT, "version": 1, "events": [{"learner": "a", "concept": "c", "question_id": "q", "correct": True, "time": "not a time"}]}])
def test_malformed_logs_fail_safely(bad):
    with pytest.raises(predictive.LogError):
        predictive.evaluate(bad)


def test_export_keeps_format_and_time_and_hides_the_name(tmp_path):
    profile = {"name": "Ada Lovelace", "quiz": {"Attention:1": {"concept": "Attention", "graded_attempts": 2, "graded_correct": 1, "graded_history": ["1m@2026-11-01T09:00:00Z", "0h@2026-11-03T09:00:00Z"]}}}
    path = tmp_path / "p.json"
    path.write_text(json.dumps(profile))
    log = predictive.export_profiles([path], salt="s")
    assert "Ada" not in json.dumps(log) and [e["correct"] for e in log["events"]] == [True, False] and log["events"][0]["time"].startswith("2026-11-01") and log["events"][0]["answer_format"] == "unknown"  # a profile that recorded no format is not assumed to be multiple choice
    profile["quiz"]["Attention:1"]["answer_formats"] = {"choice": 2}
    path.write_text(json.dumps(profile))
    assert {e["answer_format"] for e in predictive.export_profiles([path], salt="s")["events"]} == {"choice"}
    assert log["provenance"] == "unknown" and predictive.evaluate(log)["provenance"] == "unknown"


def test_the_command_line_runs_and_refuses_a_bad_file(tmp_path, capsys):
    assert cli.main(["--predictive", "--json"]) == 0 and json.loads(capsys.readouterr().out)["provenance"] == "synthetic"
    bad = tmp_path / "bad.json"
    bad.write_text("{}")
    assert cli.main(["--predictive", "--log", str(bad)]) == 2


# Reliability bins of one or two answers were reported (each with a 95% interval spanning most of 0-1) and there was no summary calibration error.
def _rows(pairs, learners=1):
    return [(f"l{i % learners}", "C", p, ok, 0) for i, (p, ok) in enumerate(pairs)]


def test_sparse_bins_are_merged_until_each_has_the_minimum_number_of_answers():
    pairs = [(0.05, False)] + [(0.45, i % 2 == 0) for i in range(30)] + [(0.55, True)] * 25 + [(0.95, True)] * 3
    table = predictive.reliability_bins(pairs)
    assert all(row["answers"] >= predictive.MIN_BIN_ANSWERS for row in table)
    assert sum(row["answers"] for row in table) == len(pairs)  # merged, not dropped
    assert [row["bin"] for row in table] == ["0.0-0.5", "0.5-1.0"]  # the lone 0.05 joins the 0.4-0.5 answers; the three at 0.95 join the bin before them


def test_too_few_answers_report_no_bin_and_no_calibration_error():
    pairs = [(0.3, True)] * (predictive.MIN_BIN_ANSWERS - 1)
    assert predictive.reliability_bins(pairs) == [] and predictive.expected_calibration_error(pairs) is None
    assert predictive.calibration(_rows(pairs, 3))["ece_95_interval"] is None


def test_the_simulated_reliability_table_has_no_bin_below_the_minimum():
    for seed in (1, 5, 11):
        report = predictive.evaluate(predictive.simulate(learners=12, answers=6, seed=seed))
        assert report["reliability"] and all(row["answers"] >= predictive.MIN_BIN_ANSWERS for row in report["reliability"])


def test_the_calibration_error_follows_its_documented_definition():
    pairs = [(0.25, i < 5) for i in range(20)] + [(0.85, i < 10) for i in range(20)]  # bin 0.2-0.3: predicted 0.25, observed 0.25; bin 0.8-0.9: predicted 0.85, observed 0.5
    assert predictive.expected_calibration_error(pairs) == pytest.approx(0.5 * 0.0 + 0.5 * 0.35)


def test_the_calibration_report_is_reproducible_and_its_interval_brackets_the_estimate():
    log = predictive.simulate()
    first, second = predictive.evaluate(log)["calibration"], predictive.evaluate(log)["calibration"]
    assert first == second and first["resamples"] == predictive.BOOTSTRAP_RESAMPLES and first["seed"] == predictive.BOOTSTRAP_SEED
    low, high = first["ece_95_interval"]
    assert 0 <= low <= high <= 1 and first["answers"] == 480 and first["learners"] == 40 and first["min_bin_answers"] == predictive.MIN_BIN_ANSWERS
    rows = predictive._predictions(log["events"])
    assert predictive.calibration(rows, resamples=200, seed=7) == predictive.calibration(rows, resamples=200, seed=7)
    assert predictive.calibration(rows, resamples=200, seed=7)["ece_95_interval"] != predictive.calibration(rows, resamples=200, seed=8)["ece_95_interval"]


def test_synthetic_calibration_stays_labelled_synthetic_and_the_text_report_shows_it():
    report = predictive.evaluate(predictive.simulate())
    assert report["provenance"] == "synthetic" and report["validated_on_real_learners"] is False and set(report["by_provenance_calibration"]) == {"synthetic"}
    text = predictive.render(report)
    assert "calibration on SYNTHETIC answers" in text and "ECE" in text and "SIMULATED" in text


def test_sources_of_different_provenance_are_never_pooled_into_one_bin():
    synthetic = predictive.simulate(learners=20, answers=6, seed=2)
    unknown = {**predictive.simulate(learners=20, answers=6, seed=3), "provenance": "unknown", "provenance_evidence": ""}
    report = predictive.evaluate(predictive.merge([synthetic, unknown]))
    assert report["provenance"] == "mixed" and report["reliability"] == [] and report["calibration"] is None  # no pooled table
    parts = report["by_provenance_calibration"]
    assert set(parts) == {"synthetic", "unknown"} and parts["synthetic"]["calibration"]["answers"] == parts["unknown"]["calibration"]["answers"] == 120
    assert all(row["answers"] >= predictive.MIN_BIN_ANSWERS for part in parts.values() for row in part["reliability"])


def test_the_real_provenance_gate_is_unchanged_by_the_calibration_report():
    big = predictive.simulate(learners=predictive.MIN_REAL_LEARNERS, answers=10)
    real = predictive.evaluate({**big, "provenance": "real", "provenance_evidence": "study 7", "consent": {"statement": "consent form 7 signed", "recorded_on": "2026-12-01"}})
    assert real["validated_on_real_learners"] is True and set(real["by_provenance_calibration"]) == {"real"}
    claimed = predictive.evaluate({**big, "provenance": "real", "provenance_evidence": ""})
    assert claimed["validated_on_real_learners"] is False and set(claimed["by_provenance_calibration"]) == {"unknown"}
