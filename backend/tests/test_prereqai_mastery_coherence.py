"""The mastery estimate, its interval and its wording describe ONE quantity: the learner's ability (the share of the concept's items they can answer by knowledge), from one posterior."""
import random

import pytest

from backend import mastery_model as m

pytestmark = pytest.mark.prereqai
CONFIDENCE, LEVELS = ("low", "medium", "high"), ("Easy", "Medium", "Hard")


def _history(rng, length):
    difficulties = {f"q{n}": rng.choice(LEVELS) for n in range(4)}
    return [(rng.random() < rng.choice((0.1, 0.5, 0.9)), rng.choice(CONFIDENCE), f"q{rng.randrange(4)}") for _ in range(length)], difficulties


def test_estimate_lies_inside_its_own_interval_for_5000_generated_histories():
    rng, violations = random.Random(2026), []
    for index in range(5000):
        answers, difficulties = _history(rng, rng.randrange(1, 25))
        r = m.estimate(answers, difficulties=difficulties)
        if not (0.0 <= r["low"] <= r["p"] <= r["high"] <= 1.0):
            violations.append((index, r["low"], r["p"], r["high"]))
        assert r["quantity"] == "ability" and r["p"] == pytest.approx(r["posterior"]["robust"]["mean"], abs=1e-3)
    assert violations == []


def test_the_reproduced_audit_case_is_now_coherent():
    r = m.estimate([(True, "medium", f"Attention:{n}") for n in (1, 2, 3, 1)])
    assert r["low"] <= r["p"] <= r["high"] and r["p"] < 0.9 and r["p_knows"] > 0.95  # the knowledge probability is a separate, named field


@pytest.mark.parametrize("answers", [[(True, "medium", "q1")], [(False, "medium", "q1")], [(True, "high", f"q{n}") for n in range(12)], [(False, "high", f"q{n}") for n in range(12)]])
def test_boundary_histories_stay_inside_the_unit_interval(answers):
    r = m.estimate(answers)
    assert 0.0 <= r["low"] <= r["p"] <= r["high"] <= 1.0


def test_no_answers_gives_no_estimate():
    assert m.estimate([]) is None


def test_decay_keeps_the_estimate_inside_its_interval():
    r = m.estimate([(True, "high", f"q{n}") for n in range(8)])
    for days in (0, 3, 30, 400):
        d = m.apply_decay(r, days, 3.0)
        assert d["low"] <= d["p"] <= d["high"]


def test_the_explanation_names_the_ability_and_does_not_call_an_interval_a_probability_bound():
    reasons = [m.estimate([(True, "high", f"q{n}") for n in range(6)])["reason"], m.estimate([(True, "medium", "q1")] * 2)["reason"]]
    assert "ability" in reasons[0] and "interval" in reasons[0] and "with some confidence" not in reasons[0]
    assert all("probability of knowing it (at least" not in reason for reason in reasons)


def test_profile_rows_report_the_same_quantity():
    from backend import learner_profile

    entry = {"concept": "Attention", "questions": 1, "attempts": 4, "knew": 4, "missed": 0, "streak": 4, "last_outcome": "knew", "last_seen": "2026-12-01T10:00:00Z", "first_seen": "2026-12-01T10:00:00Z",
             "graded_attempts": 4, "graded_correct": 4, "high_confidence_wrong": 0, "graded_history": ["1m", "1m", "1m", "1m"], "interval_hours": 24}
    row = learner_profile.mastery({"Attention:1": entry})[0]
    assert row["mastery_quantity"] == "ability" and row["mastery_low"] <= row["p_mastery"] <= row["mastery_high"] and "p_knows" in row


def test_the_page_labels_the_estimate_as_ability_with_its_interval():
    page = open("backend/web/index.html", encoding="utf-8").read()
    assert '"ability " + Math.round(m.p_mastery * 100)' in page and "90% interval" in page and "(range " not in page[page.index("function masteryCells"):][:900]
