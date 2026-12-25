"""A comparison restated with its sides swapped and the antonym of its adjective is the same comparison (audit 28 Dec 2026): "The new model is larger than the old model." was
contradicted by "The old model is smaller than the new model.", and faster / slower the same. A comparison by another attribute confirms nothing."""
import pytest

from backend.tutor.claim_support import assess

pytestmark = pytest.mark.prereqai


@pytest.mark.parametrize("claim, passage", [
    ("The new model is larger than the old model.", "The old model is smaller than the new model."),
    ("The new model is smaller than the old model.", "The old model is larger than the new model."),
    ("The new model is faster than the old model.", "The old model is slower than the new model."),
    ("The new model is better than the old model.", "The old model is worse than the new model."),
])
def test_a_mirrored_antonym_restates_the_comparison(claim, passage):
    assert assess(claim, [passage])[0]["verdict"] == "supported"


@pytest.mark.parametrize("claim, passage", [
    ("The new model is larger than the old model.", "The new model is smaller than the old model."),
    ("The new model is larger than the old model.", "The old model is larger than the new model."),
    ("The new model is faster than the old model.", "The new model is slower than the old model."),
])
def test_opposite_comparisons_stay_contradicted(claim, passage):
    assert assess(claim, [passage])[0]["verdict"] == "contradicted"


@pytest.mark.parametrize("claim, passage", [
    ("The new model is larger than the old model.", "The old model is slower than the new model."),
    ("The new model is faster than the old model.", "The old model is smaller than the new model."),
])
def test_another_attribute_is_not_the_same_comparison(claim, passage):
    assert assess(claim, [passage])[0]["verdict"] == "insufficient_evidence"
