"""Session-quiz answers follow the same elapsed-time rule as graded reviews (19 Dec audit task 3): a correct answer before the question is due, beyond the early grace, is recorded but does not
lengthen streak, interval or due; on-time answers climb the heuristic ladder as before; and the session and review paths keep the same schedule for the same history."""
from datetime import timedelta

import pytest

from backend import learner_profile, spaced_review

pytestmark = pytest.mark.prereqai
START = spaced_review.parse_time("2026-12-01T09:00:00Z")
GRADED = {"correct": True, "confidence": "high", "answer_format": "choice", "seconds": 10}


def answers(gap_hours, count, path="session"):
    entry, entries = None, []
    for i in range(count):
        moment = START + timedelta(hours=gap_hours * i)
        entry = spaced_review.update(entry, "Softmax", "knew", moment, GRADED) if path == "session" else spaced_review.graded_update(entry, "Softmax", "good", moment)
        entries.append(entry)
    return entries


def test_six_correct_answers_65_hours_apart_no_longer_reach_60_days():
    last = answers(13, 6)[-1]
    assert last["interval_hours"] == 72.0 and last["streak"] == 2
    assert (last["knew"], last["graded_attempts"], len(last["graded_history"]), last["early_answers"]) == (6, 6, 6, 4)  # every answer is kept as a record


def test_an_answer_within_the_grace_still_counts_as_on_time():
    first = spaced_review.update(None, "Softmax", "knew", START)
    on_time = spaced_review.update(first, "Softmax", "knew", START + timedelta(hours=24 - 2))  # 2 h early of a 24 h wait: inside min(6 h, 2.4 h)
    assert (on_time["streak"], on_time["interval_hours"]) == (2, 72.0) and "early_answers" not in on_time


def test_on_time_answers_climb_the_ladder_unchanged():
    entry, moment = None, START
    for expected_days in spaced_review.LADDER_DAYS:
        entry = spaced_review.update(entry, "Softmax", "knew", moment)
        assert entry["interval_hours"] == expected_days * 24
        moment = spaced_review.parse_time(entry["due"])
    assert "early_answers" not in entry


def test_a_miss_is_never_early_and_resets_the_streak():
    first = spaced_review.update(None, "Softmax", "knew", START)
    missed = spaced_review.update(first, "Softmax", "missed", START + timedelta(minutes=5))
    assert (missed["streak"], missed["interval_hours"]) == (0, 4.0)


@pytest.mark.parametrize("gap_hours", [0.1, 5, 13, 23, 30, 80])
def test_session_and_review_paths_keep_the_same_schedule_for_the_same_history(gap_hours):
    """Both paths hold or advance on the same answers (streak, counts, early answers). Their interval formulas differ by design from the third rung on (a fixed ladder versus ease
    multiplication), so the full schedule is compared while both are on the shared first two rungs (1 and 3 days)."""
    for session, review in zip(answers(gap_hours, 6), answers(gap_hours, 6, "review")):
        assert {k: session.get(k) for k in ("streak", "knew", "early_answers")} == {k: review.get(k) for k in ("streak", "knew", "early_answers")}
        if session["streak"] <= 2:
            assert (session["interval_hours"], session["due"]) == (review["interval_hours"], review["due"])


def test_record_quiz_holds_the_schedule_of_an_early_session_answer(tmp_path):
    path = learner_profile.profile_path(str(tmp_path), "a")
    learner_profile.save(path, [], [], {})
    first = learner_profile.record_quiz(path, "Softmax:1", "Softmax", "knew", moment=START, graded=GRADED)
    again = learner_profile.record_quiz(path, "Softmax:1", "Softmax", "knew", moment=START + timedelta(hours=1), graded=GRADED)
    assert (again["due"], again["streak"], again["knew"], again["graded_attempts"]) == (first["due"], 1, 2, 2)
    learner_profile.validate_imported(learner_profile._quiz_entries(learner_profile.load_full(path)[0]["quiz"]), START + timedelta(hours=1))
