"""A comparison of amounts restated with its sides swapped and its direction turned is the same comparison (audit 28 Dec 2026): "The new model uses more layers than the old model."
was contradicted by "The old model uses fewer layers than the new model.", because "more" against "fewer" was read as an opposite and the "uses more X than" form had no sides."""
import pytest

from backend.tutor.claim_support import assess

pytestmark = pytest.mark.prereqai


@pytest.mark.parametrize("claim, passage", [
    ("The new model uses more layers than the old model.", "The old model uses fewer layers than the new model."),
    ("The new model uses fewer layers than the old model.", "The old model uses more layers than the new model."),
])
def test_a_mirrored_restatement_is_supported(claim, passage):
    assert assess(claim, [passage])[0]["verdict"] == "supported"


@pytest.mark.parametrize("claim, passage", [
    ("The new model uses more layers than the old model.", "The new model uses fewer layers than the old model."),
    ("The new model uses more layers than the old model.", "The old model uses more layers than the new model."),
    ("A larger model is better than a smaller one.", "A smaller model is better than a larger one."),
    ("The new model is faster than the old model.", "The old model is faster than the new model."),
])
def test_genuine_opposites_stay_contradicted(claim, passage):
    assert assess(claim, [passage])[0]["verdict"] == "contradicted"
