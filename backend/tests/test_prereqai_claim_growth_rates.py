"""A claim that gives a cost another growth rate than the passage ("linearly" for "quadratically", O(n) for O(n^2)) is contradicted; the same class written another way stays supported. Development cases
written by an AI assistant (15 Dec 2026 audit probe): not validation data."""
import pytest

from backend.tutor import claim_support as cs

pytestmark = pytest.mark.prereqai

PASSAGE = "The attention cost grows quadratically with sequence length."


@pytest.mark.parametrize("claim", ["The attention cost grows linearly with sequence length.", "The attention cost grows exponentially with sequence length.", "The attention cost is O(n) in sequence length.",
                                   "The attention cost grows logarithmically with sequence length."])
def test_another_growth_class_is_contradicted(claim):
    assert cs.assess(claim, [PASSAGE])[0]["verdict"] == "contradicted"


@pytest.mark.parametrize(("passage", "claim"), [(PASSAGE, PASSAGE), ("The attention cost grows linearly with sequence length.", "The attention cost is O(n) in sequence length."),
                                                ("The attention cost grows sublinearly with sequence length.", "The attention cost grows sublinearly with sequence length.")])
def test_the_same_class_stays_supported(passage, claim):
    assert cs.assess(claim, [passage])[0]["verdict"] == "supported"
