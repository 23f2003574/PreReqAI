import random
from datetime import datetime, timedelta, timezone

import pytest

from backend import learner_profile, spaced_review, study_calendar
from backend.tests.test_prereqai_refresh_forecast import _quiz

pytestmark = pytest.mark.prereqai
NOW = datetime(2026, 12, 20, 9, tzinfo=timezone.utc)
CONCEPTS = ["Calculus", "Probability", "Softmax", "Backpropagation", "Gradient Descent", "Attention", "Dropout", "Overfitting", "Regularization", "Beam Search"]


@pytest.fixture(autouse=True)
def default_forgetting_rate(monkeypatch):
    """These tests are about the ORDER of reviews against forecast lapse dates, on fixtures whose answers are all right (which a per-learner estimate would read as a very high retention): they fix the default rate so the ordering policy is what is measured."""
    from backend import mastery_model

    monkeypatch.setattr(mastery_model, "MIN_RETENTION_EVENTS", 10 ** 9)


def _profile(count, days_ago=2):
    quiz = {}
    for concept in CONCEPTS[:count]:
        quiz.update(_quiz(days_ago, concept=concept))
    return quiz


def _plan(quiz, cap, now=NOW):
    queue = spaced_review.queue(quiz, now, upcoming_limit=len(quiz))
    items = [*queue["due"], *queue["upcoming"]]
    deadlines, carried = learner_profile.review_deadlines(quiz, items, now)
    return items, deadlines, carried, spaced_review.schedule(items, now.date(), cap, 90, deadlines, learner_profile.review_ranks({i["concept"] for i in items}))


def _day_of(schedule):
    return {i["question_id"]: day["date"] for day in schedule["days"] for i in day["items"]}


def test_the_old_ordering_could_review_a_concept_after_it_had_lapsed_and_the_policy_does_not():
    quiz = _profile(10)
    forecast = {f["concept"]: f for f in learner_profile.refresh_forecast(quiz, NOW, 365)}
    assert len(forecast) == 10
    items, deadlines, carried, plan = _plan(quiz, cap=2)
    old = spaced_review.schedule(items, NOW.date(), 2, 90)  # no deadlines: the earlier behaviour
    placed_old, placed_new = _day_of(old), _day_of(plan)

    def late(placed):
        bad = 0
        for concept, found in carried.items():
            lapse = datetime.strptime(forecast[concept]["due"], "%Y-%m-%dT%H:%M:%SZ").date()
            first = min(placed[q] for q in placed if q.startswith(concept + ":"))
            bad += first > lapse.isoformat()
        return bad

    assert late(placed_old) >= 1 and late(placed_new) == 0


def test_every_forecast_concept_is_scheduled_before_its_lapse_whenever_the_cap_allows():
    for seed in range(25):
        rng = random.Random(seed)
        count, cap = rng.randint(3, 10), rng.randint(1, 4)
        quiz = _profile(count, days_ago=rng.randint(0, 6))
        items, deadlines, carried, plan = _plan(quiz, cap)
        placed = _day_of(plan)
        days = sorted(deadlines.values())
        feasible = all(sum(1 for d in days if d <= day) <= cap * ((day - NOW.date()).days + 1) for day in days)
        if feasible:
            assert all(datetime.strptime(placed[q], "%Y-%m-%d").date() <= deadline for q, deadline in deadlines.items()), seed
        assert sum(len(day["items"]) for day in plan["days"]) + len(plan["deferred"]) == len(items) and all(day["count"] <= cap for day in plan["days"])


def test_a_concept_that_others_build_on_is_reviewed_first_on_the_same_day():
    items = [{"question_id": "B:1", "concept": "B", "due": "2026-12-20T08:00:00Z"}, {"question_id": "A:1", "concept": "A", "due": "2026-12-20T08:00:00Z"}]
    plan = spaced_review.schedule(items, NOW.date(), 1, 10, rank={"A": 0, "B": 2})
    assert [day["items"][0]["concept"] for day in plan["days"]] == ["A", "B"]
    ranks = learner_profile.review_ranks({"Softmax", "Large Language Model"})
    assert ranks["Softmax"] < ranks["Large Language Model"]


def test_sparse_evidence_is_reviewed_earlier_than_the_forecast_lapse():
    quiz = _quiz(2)
    for entry in quiz.values():
        entry["graded_history"] = entry["graded_history"][-2:]
        entry.update(graded_attempts=len(entry["graded_history"]), graded_correct=len(entry["graded_history"]))
    full = _quiz(2)
    items = [*spaced_review.queue(full, NOW, 10)["due"], *spaced_review.queue(full, NOW, 10)["upcoming"]]
    deadlines_full, carried_full = learner_profile.review_deadlines(full, items, NOW)
    assert not [c for c in carried_full.values() if c["review_by"] != c["due"]]  # plenty of evidence: the lapse itself
    sparse_items = [*spaced_review.queue(quiz, NOW, 10)["due"], *spaced_review.queue(quiz, NOW, 10)["upcoming"]]
    sparse = learner_profile.review_deadlines(quiz, sparse_items, NOW)[1]
    assert all(c["review_by"] <= c["due"] for c in sparse.values())


def test_the_review_api_schedule_and_calendar_show_one_plan(tmp_path, monkeypatch):
    monkeypatch.setattr(spaced_review, "now", lambda: NOW)  # the answers are dated from NOW: against the real clock they fell overdue on 28 Dec 2026, more than two reviews a day can place in time
    path = tmp_path / "me.json"
    learner_profile.save(path, [], [], _profile(4, days_ago=1))
    schedule, problem = learner_profile.review_schedule(path, None, 2, 90)
    assert not problem and len(schedule["refreshes"]) == 4
    placed = _day_of(schedule)
    for refresh in schedule["refreshes"]:
        assert refresh["date"] == placed[refresh["scheduled_by"]] and refresh["date"] <= refresh["due"][:10]
    calendar = {"days": [{"date": schedule["days"][0]["date"], "hours": 1.0}], "daily_hours": 3.0}
    study_calendar.add_reviews(calendar, schedule)
    assert [r["date"] for r in calendar["refreshes"]] == [r["date"] for r in schedule["refreshes"]] and all(r["minutes"] == 0.0 for r in calendar["refreshes"])
    assert sum(day["count"] for day in calendar["reviews"]) == sum(day["count"] for day in schedule["days"])  # nothing counted twice
