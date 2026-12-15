"""A claim that includes what the passage excepts ("including" for "except"), or lets a condition not matter that the passage makes one ("even if" for "unless"), is contradicted; the passage's own marker, or a
claim that uses neither, stays as it was. Development cases written by an AI assistant (15 Dec 2026 audit probe): not validation data."""
import pytest

from backend.tutor import claim_support as cs

pytestmark = pytest.mark.prereqai

OPPOSED = [
    ("Every expert is used except the last one in each layer.", "Every expert is used including the last one in each layer."),
    ("Every expert is used including the last one in each layer.", "Every expert is used except the last one in each layer."),
    ("The model is trained unless the loss diverges.", "The model is trained even if the loss diverges."),
    ("The model is trained even if the loss diverges.", "The model is trained unless the loss diverges."),
]
KEPT = [
    ("Every expert is used except the last one in each layer.", "Every expert is used except the last one in each layer."),
    ("Every expert is used except the last one in each layer.", "Every expert is used in each layer."),
    ("The model is trained unless the loss diverges.", "The model is trained unless the loss diverges."),
]


@pytest.mark.parametrize(("passage", "claim"), OPPOSED)
def test_a_claim_with_the_opposite_marker_is_contradicted(passage, claim):
    assert cs.assess(claim, [passage])[0]["verdict"] == "contradicted"


@pytest.mark.parametrize(("passage", "claim"), KEPT)
def test_the_same_marker_or_none_stays_supported(passage, claim):
    assert cs.assess(claim, [passage])[0]["verdict"] == "supported"
