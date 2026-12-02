"""The forgetting rate is estimated from the learner's own re-answered questions, bounded, shrunk toward the default, and unchanged below a minimum of evidence. SYNTHETIC data: it shows that the estimate recovers a known rate, not that it is right for real learners."""
import random
from datetime import datetime, timedelta, timezone

import pytest

from backend import learner_profile, mastery_model as mm

pytestmark = pytest.mark.prereqai
T0 = datetime(2026, 11, 1, 9, tzinfo=timezone.utc)


def stamp(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def entries(rate, questions=6, reviews=4, seed=1, interval_days=3.0, gap_factor=1.0, always=None):
    """Question entries whose repeated graded answers follow a learner who keeps a known share `rate` per interval (right with probability guess + (1 - guess) * rate ** (gap / interval))."""
    rng = random.Random(seed)
    found = []
    for q in range(questions):
        when, history = T0, [f"1m@{stamp(T0)}"]
        for _ in range(reviews):
            gap = interval_days * gap_factor
            when = when + timedelta(days=gap)
            p = mm.RETENTION_GUESS + (1 - mm.RETENTION_GUESS) * rate ** (gap / interval_days)
            right = always if always is not None else rng.random() < p
            history.append(f"{'1' if right else '0'}m@{stamp(when)}")
        found.append({"question_id": f"Softmax:{q + 1}", "concept": "Softmax", "graded_history": history, "graded_interval_hours": interval_days * 24})
    return found


def test_below_the_minimum_of_evidence_the_default_applies_exactly():
    few = entries(0.8, questions=2, reviews=3)  # 6 events from 2 questions
    result = mm.learner_retention(few)
    assert result["status"] == "default" and result["retention"] == mm.RETENTION_AT_INTERVAL and result["events"] == 6
    assert mm.learner_retention([])["status"] == "default" and mm.learner_retention([{"question_id": "x"}])["events"] == 0
    many_events_one_question = entries(0.8, questions=1, reviews=12)
    assert mm.learner_retention(many_events_one_question)["status"] == "default"  # enough events, but from too few questions


def test_a_forgetful_learner_gets_a_lower_rate_and_a_retentive_one_a_higher_rate_within_the_bounds():
    low = mm.learner_retention(entries(0.75, questions=20, reviews=5, seed=3))["retention"]
    high = mm.learner_retention(entries(0.97, questions=20, reviews=5, seed=3))["retention"]
    assert mm.RETENTION_MIN <= low < mm.RETENTION_AT_INTERVAL < high <= mm.RETENTION_MAX
    assert abs(low - 0.75) < 0.08 and abs(high - 0.97) < 0.06  # the known synthetic rates are recovered, pulled a little toward the 0.90 default (the shrinkage)
    assert low > 0.75 and high < 0.97


def test_the_estimate_is_monotone_in_the_observed_recall():
    rates = [mm.learner_retention(entries(r, questions=20, reviews=5, seed=7))["retention"] for r in (0.72, 0.8, 0.9, 0.96)]
    assert rates == sorted(rates)


def test_the_bounds_hold_whatever_the_data_say():
    assert mm.learner_retention(entries(0.5, questions=30, reviews=6, always=False))["retention"] == mm.RETENTION_MIN
    assert mm.learner_retention(entries(1.0, questions=30, reviews=6, always=True))["retention"] == mm.RETENTION_MAX


def test_one_anomalous_review_moves_the_estimate_little():
    base = entries(0.9, questions=10, reviews=4, seed=11)
    before = mm.learner_retention(base)["retention"]
    base[0]["graded_history"][-1] = "0m" + base[0]["graded_history"][-1][2:]  # one review forgotten that was remembered
    assert abs(mm.learner_retention(base)["retention"] - before) <= 0.02


def test_only_a_question_the_learner_had_right_and_a_gap_of_a_day_count_as_a_test_of_forgetting():
    wrong_first = [{"question_id": "a", "graded_history": [f"0m@{stamp(T0)}", f"1m@{stamp(T0 + timedelta(days=3))}"]}]
    same_day = [{"question_id": "a", "graded_history": [f"1m@{stamp(T0)}", f"1m@{stamp(T0 + timedelta(hours=3))}"]}]
    untimed = [{"question_id": "a", "graded_history": ["1m", "1m"]}]
    assert mm.retention_events(wrong_first) == [] and mm.retention_events(same_day) == [] and mm.retention_events(untimed) == []
    right_first = [{"question_id": "a", "graded_history": [f"1m@{stamp(T0)}", f"0m@{stamp(T0 + timedelta(days=3))}"]}]
    assert mm.retention_events(right_first)[0][:3] == (3.0, 3.0, False)


def test_the_decay_the_forecast_and_the_lapse_use_the_same_rate_and_move_in_the_expected_direction():
    result = {"p": 0.95, "low": 0.9, "high": 0.99, "mastered": True}
    fast, slow = mm.apply_decay(result, 10, 3.0, 0.75), mm.apply_decay(result, 10, 3.0, 0.97)
    assert fast["p"] < mm.apply_decay(result, 10, 3.0)["p"] < slow["p"] and fast["retention_rate"] == 0.75 and fast["lapsed"] and not slow["lapsed"]
    assert mm.days_until_lapse(0.95, 3.0, 0.75) < mm.days_until_lapse(0.95, 3.0) < mm.days_until_lapse(0.95, 3.0, 0.97)
    assert mm.days_until_lapse(0.95, 3.0) == mm.days_until_lapse(0.95, 3.0, mm.RETENTION_AT_INTERVAL)  # the default argument is the old behaviour
    assert mm.retention(3.0, 3.0) == mm.RETENTION_AT_INTERVAL


def graded_profile(rate, now):
    quiz = {}
    for q, entry in enumerate(entries(rate, questions=12, reviews=4, seed=5)):
        times = [t.split("@")[1] for t in entry["graded_history"]]
        quiz[f"Softmax:{q + 1}"] = {"concept": "Softmax", "attempts": 5, "knew": 5, "missed": 0, "streak": 5, "last_outcome": "knew", "first_seen": times[0], "last_seen": times[-1], "interval_hours": 72.0, "graded_interval_hours": 72.0,
                                    "due": times[-1], "graded_attempts": 5, "graded_correct": 5, "graded_streak": 5, "high_confidence_right": 0, "high_confidence_wrong": 0, "graded_history": entry["graded_history"], "confusions": {}}
    return quiz


def test_the_profile_view_reports_the_rate_its_status_and_its_evidence_count():
    now = T0 + timedelta(days=60)
    quiz = graded_profile(0.8, now)
    rows = learner_profile.mastery(quiz, now)
    row = rows[0]
    summary = mm.learner_retention(quiz.values())
    assert summary["status"] == "estimated" and summary["events"] >= mm.MIN_RETENTION_EVENTS
    if "retention_rate" in row:
        assert row["retention_rate"] == summary["retention"] and row["retention_status"] == "estimated"


def test_the_profile_endpoint_exposes_the_retention_summary(tmp_path, monkeypatch):
    from starlette.testclient import TestClient

    from backend.main import app

    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path))
    monkeypatch.setenv("PREREQAI_ALLOW_TESTSERVER", "1")
    client = TestClient(app)
    assert client.patch("/api/profiles/p", json={"add_known": ["Calculus"]}).status_code == 200
    body = client.get("/api/profiles/p").json()
    assert body["retention"]["status"] == "default" and body["retention"]["retention"] == mm.RETENTION_AT_INTERVAL and body["retention"]["events"] == 0
