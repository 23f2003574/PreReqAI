"""Forgetting widens the mastery interval, it never narrows it.

Before this fix apply_decay moved p, low and high toward PRIOR with the same factor, so the interval collapsed: five right answers gave a 90% interval about 0.7 wide at the last answer and a
point (width 0.0) a year later, more certainty from less evidence. Now the interval is the hull of the last answer's interval and its retention-weighted mix with the no-evidence interval."""
import pytest

from backend import mastery_model as m

DAYS = (0, 1, 3, 7, 30, 90, 365, 3650)


def _history(pattern):
    return m.estimate([(ok, "medium", f"Graphs:q{i % 3}") for i, ok in enumerate(pattern)])


HISTORIES = {
    "five right": [True] * 5,
    "mixed": [True, False, True, True, False, True],
    "mostly wrong": [False, False, True, False],
    "one answer": [True],
}


@pytest.mark.parametrize("name", sorted(HISTORIES))
@pytest.mark.parametrize("interval_days", [1.0, 3.0, 14.0])
def test_the_interval_width_never_shrinks_as_days_pass(name, interval_days):
    result = _history(HISTORIES[name])
    widths = []
    for days in DAYS:
        out = m.apply_decay(result, days, interval_days)
        assert out["low"] <= out["p"] <= out["high"], (name, days, out["low"], out["p"], out["high"])
        assert 0.0 <= out["low"] and out["high"] <= 1.0
        widths.append(round(out["high"] - out["low"], 3))
    assert widths == sorted(widths), (name, widths)
    assert widths[0] == round(result["high"] - result["low"], 3)  # day 0 is the last answer's interval


@pytest.mark.parametrize("name", sorted(HISTORIES))
def test_every_later_interval_contains_every_earlier_one(name):
    result = _history(HISTORIES[name])
    previous = (result["low"], result["high"])
    for days in DAYS[1:]:
        out = m.apply_decay(result, days, 3.0)
        assert out["low"] <= previous[0] and out["high"] >= previous[1], (name, days, previous, (out["low"], out["high"]))
        previous = (out["low"], out["high"])


def test_after_long_forgetting_the_interval_covers_the_no_evidence_interval():
    prior_low, prior_high = m.no_evidence_interval()
    assert prior_low < m.PRIOR < prior_high
    out = m.apply_decay(_history([True] * 5), 3650, 1.0)
    assert out["low"] <= round(prior_low, 3) + 0.001 and out["high"] >= round(prior_high, 3) - 0.001
    assert out["high"] - out["low"] > 0.85  # was 0.0 before the fix


def test_five_right_answers_a_year_later_are_not_a_point_estimate():
    result = _history([True] * 5)
    at_answer = result["high"] - result["low"]
    year = m.apply_decay(result, 365, 1.0)
    assert year["high"] - year["low"] >= at_answer
    assert year["p"] == pytest.approx(m.PRIOR, abs=0.01)  # the estimate itself still falls to the prior, as before


def test_the_point_estimate_and_lapse_rule_are_unchanged():
    result = _history([True] * 6)
    for days in (0, 5, 40):
        out = m.apply_decay(result, days, 2.0)
        assert out["p"] == round(m.decay(result["p"], days, 2.0), 3)
        assert out["p_knows"] == round(m.decay(result["p_knows"], days, 2.0), 3)
        assert out["lapsed"] == (bool(result["mastered"]) and out["p_knows"] < m.REFRESH_P)


def test_decayed_interval_is_the_identity_at_full_retention_and_holds_the_estimate():
    assert m.decayed_interval(0.4, 0.9, 0.7, 1.0) == (0.4, 0.9)
    low, high = m.decayed_interval(0.6, 0.7, 0.3, 0.5)
    assert low <= 0.3 <= high and low < 0.6 and high > 0.7
    assert m.decayed_interval(0.4, 0.9, 0.7, 2.0) == (0.4, 0.9)  # retention is clamped to [0, 1]
