"""The mastery interval is a Beta credible interval: bounded, skewed near the ends, narrower with more evidence."""
import pytest

from backend import mastery_model as m

pytestmark = pytest.mark.prereqai


def test_beta_cdf_matches_closed_forms():
    assert m.beta_cdf(0.3, 1, 1) == pytest.approx(0.3, abs=1e-9)  # uniform
    assert m.beta_cdf(0.5, 2, 2) == pytest.approx(0.5, abs=1e-9)  # symmetric
    assert m.beta_cdf(0.5, 2, 1) == pytest.approx(0.25, abs=1e-9)  # x**2
    assert m.beta_cdf(0, 3, 4) == 0 and m.beta_cdf(1, 3, 4) == 1


def test_the_interval_holds_the_estimate_and_stays_in_bounds():
    for p in (0.02, 0.3, 0.5, 0.95, 0.999):
        for n in (1, 4, 20):
            low, high = m.credible_interval(p, n)
            assert 0 <= low <= p <= high <= 1


def test_more_evidence_narrows_it_and_the_level_is_honoured():
    widths = [h - l for l, h in (m.credible_interval(0.8, n) for n in (2, 8, 32))]
    assert widths[0] > widths[1] > widths[2]
    low, high = m.credible_interval(0.7, 10, 0.9)
    assert m.beta_cdf(low, 7, 3) == pytest.approx(0.05, abs=1e-6) and m.beta_cdf(high, 7, 3) == pytest.approx(0.95, abs=1e-6)


def test_near_the_top_the_lower_end_is_not_a_symmetric_normal_one():
    low, high = m.credible_interval(0.97, 6)
    assert high <= 1.0 and 0.97 - low > 0.1  # a normal interval on 6 answers would give a lower end of about 0.88


def test_estimate_reports_the_ability_posterior_and_its_version():
    result = m.estimate([(True, "medium", "q1"), (False, "medium", "q2"), (True, "medium", "q3"), (True, "medium", "q4")])
    post = result["posterior"]
    assert post["model"] == "ability-grid" and post["version"] == m.MODEL_VERSION == 2
    assert result["low"] == pytest.approx(post["robust"]["low"], abs=1e-3) and result["high"] == pytest.approx(post["robust"]["high"], abs=1e-3)
    assert 0 < result["low"] < result["high"] < 1 and result["p_mastered_ability"] == pytest.approx(post["p_mastered_ability"], abs=1e-3)
