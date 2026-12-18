"""A review's interval follows the time that really passed (18 Dec audit task 3): successes given before the item is due cannot lengthen the wait, however many are made at once; on-time and
overdue reviews follow the existing policy. The interval policy itself stays a heuristic, not validated against learners."""
import os
import tempfile
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from backend import learner_profile, spaced_review as sr
from backend.main import app

T0 = datetime(2026, 12, 18, 10, tzinfo=timezone.utc)


def run(grades_at, entry=None):
    for grade, moment in grades_at:
        entry = sr.graded_update(entry, "Attention", grade, moment)
    return entry


def test_six_easy_grades_in_the_same_instant_no_longer_reach_a_year():
    entry = run([("easy", T0)] * 6)
    assert entry["interval_hours"] == 33.6 and entry["streak"] == 1 and entry["attempts"] == 6 and entry["knew"] == 6
    assert entry["due"] == sr.stamp(T0 + timedelta(hours=33.6))


def test_early_successes_keep_streak_ease_interval_and_due_but_are_counted():
    first = run([("good", T0)])
    early = sr.graded_update(first, "Attention", "easy", T0 + timedelta(hours=3), graded={"correct": True, "confidence": "high"})
    assert {k: early[k] for k in ("streak", "ease", "interval_hours", "due")} == {k: first[k] for k in ("streak", "ease", "interval_hours", "due")}
    assert early["attempts"] == 2 and early["last_grade"] == "easy" and early["last_seen"] == sr.stamp(T0 + timedelta(hours=3)) and early["graded_attempts"] == 1


def test_on_time_reviews_follow_the_existing_ladder():
    entry = run([("good", T0)])
    entry = run([("good", T0 + timedelta(hours=24))], entry)
    assert (entry["streak"], entry["interval_hours"]) == (2, 72.0)
    entry = run([("good", T0 + timedelta(hours=24 + 72))], entry)
    assert entry["streak"] == 3 and entry["interval_hours"] == round(72.0 * 2.5, 2)


def test_a_review_inside_the_grace_before_the_due_time_counts_as_on_time():
    first = run([("good", T0)])  # due 24 h later, grace 2.4 h
    assert run([("good", T0 + timedelta(hours=22))], first)["streak"] == 2
    assert run([("good", T0 + timedelta(hours=21))], first)["streak"] == 1


def test_an_overdue_review_grows_from_the_planned_wait_as_before():
    first = run([("good", T0)])
    late = run([("good", T0 + timedelta(days=30))], first)
    assert (late["streak"], late["interval_hours"]) == (2, 72.0)


def test_a_miss_is_never_early_and_resets_at_once():
    first = run([("good", T0)] + [("good", T0 + timedelta(hours=24))])
    miss = run([("again", T0 + timedelta(hours=25))], first)
    assert miss["streak"] == 0 and miss["interval_hours"] == sr.MISSED_RETRY.total_seconds() / 3600


def test_an_old_entry_without_a_due_time_is_not_treated_as_early():
    entry = {"concept": "Attention", "attempts": 2, "knew": 2, "missed": 0, "streak": 2, "last_outcome": "knew", "first_seen": sr.stamp(T0), "last_seen": sr.stamp(T0), "interval_hours": 72}
    assert sr.graded_update(entry, "Attention", "good", T0)["streak"] == 3


def test_the_api_cram_no_longer_pushes_the_review_a_year_out(monkeypatch):
    with tempfile.TemporaryDirectory() as directory:
        monkeypatch.setenv("PREREQAI_PROFILE_DIR", directory)
        client = TestClient(app, base_url="http://localhost")
        learner_profile.record_quiz(learner_profile.profile_path(directory, "cram"), "Attention:1", "Attention", "missed")
        due = []
        for _ in range(6):
            reply = client.post("/api/review/grade", json={"question_id": "Attention:1", "concept": "Attention", "grade": "easy", "profile": "cram"}).json()
            due.append(reply["next_review"])
        assert len(set(due[1:])) == 1  # every grade after the first success was early, and left the due time alone
        assert sr.parse_time(due[-1]) - sr.now() < timedelta(days=3)
