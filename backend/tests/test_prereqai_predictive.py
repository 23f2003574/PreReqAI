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
