"""An up word against a down word is a contradiction only when both are about the same thing (audit 28 Dec 2026): "The new model uses more heads than the old model." was
contradicted by "The old model uses fewer layers than the new model.", although heads and layers are two different amounts."""
import pytest

from backend.tutor.claim_support import assess

pytestmark = pytest.mark.prereqai


@pytest.mark.parametrize("claim, passage", [
    ("The new model uses more heads than the old model.", "The old model uses fewer layers than the new model."),
    ("The new model has more heads than the old model.", "The old model has fewer layers than the new model."),
    ("The new model has more heads than the old model.", "The new model has fewer layers than the old model."),
])
def test_amounts_of_different_things_do_not_clash(claim, passage):
    assert assess(claim, [passage])[0]["verdict"] == "insufficient_evidence"


@pytest.mark.parametrize("claim, passage, expected", [
    ("The new model uses more heads than the old model.", "The new model uses fewer heads than the old model.", "contradicted"),
    ("The new model has more heads than the old model.", "The new model has fewer heads than the old model.", "contradicted"),
    ("The new model uses more parameters than the old model.", "The new model uses fewer parameters than the old model.", "contradicted"),
    ("The new model uses more layers than the old model.", "The old model uses fewer layers than the new model.", "supported"),
])
def test_the_same_amount_keeps_its_direction(claim, passage, expected):
    assert assess(claim, [passage])[0]["verdict"] == expected
