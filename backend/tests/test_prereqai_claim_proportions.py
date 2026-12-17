"""The claim verifier compares a claimed share with a stated part of a whole (17 Dec audit task 5): "half / most / all of the experts" against "selects 2 of 8 experts" and "half of the
parameters" against "47B parameters ... 13B active" are contradicted; a share the ratio backs ("a quarter", "less than a third", "about 28%") stays supported; a universal over a thing the
passage only counts ("two experts") or bounds ("the previous W tokens") is not supported. Shares are intervals: "about" widens one, "more/less than" opens it; nothing is an exact equality.
Independent of the comparison rule (task 4). The first cases are the audit's; the rest were written after the rule."""
import pytest

from backend.tutor.claim_support import CONTRADICTED, SUPPORTED, assess

pytestmark = pytest.mark.prereqai
MIXTRAL = "Mixtral has 8 experts per layer and the router selects 2 of them for each token."
ACTIVE = "Each token has access to 47B parameters, but only uses 13B active parameters during inference."
WRONG = [
    ("The router selects half of the experts for each token.", MIXTRAL), ("The router selects most of the experts for each token.", MIXTRAL),
    ("The router selects all experts for each token.", MIXTRAL), ("Half of the parameters are active during inference.", ACTIVE),
    ("Most of the parameters are active during inference.", ACTIVE), ("Over 90% of the parameters are active during inference.", ACTIVE),
    ("Three quarters of the reviewers agreed with the label.", "Only 3 of 12 reviewers agreed with the label."),
    ("A majority of the prompts were answered correctly.", "The model answered 40 of 100 prompts correctly."),
    ("About half of the layers use local attention.", "The network uses local attention in 6 of 32 layers."),
]
RIGHT = [
    ("The router selects a quarter of the experts for each token.", MIXTRAL), ("Less than a third of the parameters are active during inference.", ACTIVE),
    ("About a quarter of the parameters are active during inference.", ACTIVE), ("About 28% of the parameters are active during inference.", ACTIVE),
    ("A quarter of the reviewers agreed with the label.", "Only 3 of 12 reviewers agreed with the label."),
    ("Less than half of the prompts were answered correctly.", "The model answered 40 of 100 prompts correctly."),
    ("Roughly a fifth of the layers use local attention.", "The network uses local attention in 6 of 32 layers."),
    ("Every layer uses grouped-query attention.", "Every layer uses grouped-query attention with 8 key-value heads."),
    ("Each token uses 13B active parameters during inference.", ACTIVE),
]
UNIVERSAL = [
    ("All experts are active for every token.", "Two experts are active for every token."),
    ("Sliding window attention attends to all previous tokens.", "Sliding window attention attends to the previous W tokens."),
    ("Each token is processed by every expert.", "Each token is processed by two experts."),
    ("The cache stores all previous keys.", "The cache stores the last 4096 keys."),
]


@pytest.mark.parametrize("claim,passage", WRONG)
def test_a_share_outside_the_stated_ratio_is_contradicted(claim, passage):
    (row,) = assess(claim, [passage])
    assert row["verdict"] == CONTRADICTED, row


@pytest.mark.parametrize("claim,passage", RIGHT)
def test_a_share_the_ratio_backs_stays_supported(claim, passage):
    (row,) = assess(claim, [passage])
    assert row["verdict"] == SUPPORTED, row


@pytest.mark.parametrize("claim,passage", UNIVERSAL)
def test_a_universal_over_a_counted_or_bounded_set_is_not_supported(claim, passage):
    (row,) = assess(claim, [passage])
    assert row["verdict"] != SUPPORTED, row


def test_boundaries_and_approximation():
    from backend.tutor import claim_support as cs

    def interval(text):
        return cs._share_interval(next(cs._SHARE.finditer(text)))
    assert interval("half of the experts") == pytest.approx((0.45, 0.55)) and interval("about half of the experts") == pytest.approx((0.35, 0.65))
    low, high = interval("more than half of the experts")
    assert low > 0.5 and high == 1.0
    assert interval("at most a quarter of the layers") == pytest.approx((0.0, 0.25))
    assert cs._stated_ratios("the router selects 2 of 8 experts")["expert"] == (2.0, 8.0)
    (row,) = assess("Exactly half of the experts are selected.", ["The router selects 4 of 8 experts."])
    assert row["verdict"] != CONTRADICTED  # 4 of 8 is half: never a contradiction
    (row,) = assess("The router selects half of the experts for each token.", [MIXTRAL])
    assert "2 of 8 (25%)" in row["reason"]
