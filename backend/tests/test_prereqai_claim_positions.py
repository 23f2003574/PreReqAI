"""A claim that moves a statement to another position ("the second layer" for "the first layer", "the last 1000 steps" for "the first 1000 steps") is contradicted; the same position, or a claim that names none,
stays as it was. Development cases written by an AI assistant (15 Dec 2026 audit probe): not validation data."""
import pytest

from backend.tutor import claim_support as cs

pytestmark = pytest.mark.prereqai

MOVED = [
    ("The first layer uses sliding window attention with a window of 4096 tokens.", "The second layer uses sliding window attention with a window of 4096 tokens."),
    ("The learning rate is warmed up linearly for the first 1000 steps.", "The learning rate is warmed up linearly for the last 1000 steps."),
    ("Dropout is applied after the final layer of the network.", "Dropout is applied after the first layer of the network."),
]
KEPT = [
    ("The first layer uses sliding window attention with a window of 4096 tokens.", "The first layer uses sliding window attention with a window of 4096 tokens."),
    ("The initial layer uses sliding window attention with a window of 4096 tokens.", "The first layer uses sliding window attention with a window of 4096 tokens."),
    ("The first layer uses sliding window attention with a window of 4096 tokens.", "The layer uses sliding window attention with a window of 4096 tokens."),
]


@pytest.mark.parametrize(("passage", "claim"), MOVED)
def test_a_claim_in_another_position_is_contradicted(passage, claim):
    assert cs.assess(claim, [passage])[0]["verdict"] == "contradicted"


@pytest.mark.parametrize(("passage", "claim"), KEPT)
def test_the_same_position_or_none_stays_supported(passage, claim):
    assert cs.assess(claim, [passage])[0]["verdict"] == "supported"
