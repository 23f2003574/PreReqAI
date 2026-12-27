"""A term added to a quantity is not one subtracted from it (audit 24 Dec 2026): "The KL penalty is added to the reward." against "The KL penalty is subtracted from the reward."
was only INSUFFICIENT. The verbs alone decide nothing when the claim and the passage name different quantities."""
import pytest

from backend.tutor.claim_support import assess

pytestmark = pytest.mark.prereqai


def verdict(claim, passage):
    found = assess(claim, [passage])
    return found[0]["verdict"] if found else None


@pytest.mark.parametrize("claim, passage", [
    ("The KL penalty is added to the reward.", "The KL penalty is subtracted from the reward."),
    ("The KL penalty is subtracted from the reward.", "The KL penalty is added to the reward."),
    ("The bias term is added to the logits.", "The bias term is removed from the logits."),
    ("The method adds the entropy bonus to the objective.", "The method subtracts the entropy bonus from the objective."),
])
def test_added_against_subtracted_is_contradicted(claim, passage):
    assert verdict(claim, passage) == "contradicted"


def test_the_same_operation_is_supported():
    assert verdict("The KL penalty is added to the reward.", "The KL penalty is added to the reward.") == "supported"


@pytest.mark.parametrize("claim, passage", [
    ("The KL penalty is added to the loss.", "The KL penalty is subtracted from the reward."),
    ("The KL penalty is added to the reward.", "The baseline is subtracted from the reward and the KL penalty is added to the reward."),
])
def test_another_quantity_or_another_clause_is_no_contradiction(claim, passage):
    assert verdict(claim, passage) != "contradicted"
