"""An effect word is bound to its own clause's object (audit 26 Dec 2026): "The auxiliary loss hurts accuracy." against "The auxiliary loss hurts perplexity but improves accuracy."
was supported, because the passage's "hurts" clause was taken as the claim's own although it hurts perplexity, and accuracy is what the "improves" clause is about."""
import pytest

from backend.tutor.claim_support import _pair_of_facts, assess

pytestmark = pytest.mark.prereqai
MIXED = "The auxiliary loss hurts perplexity but improves accuracy."


def _verdict(claim, passage=MIXED):
    return assess(claim, [passage])[0]["verdict"]


@pytest.mark.parametrize("claim", ["The auxiliary loss hurts accuracy.", "The auxiliary loss improves perplexity."])
def test_the_effect_on_the_other_clause_object_is_contradicted(claim):
    assert _verdict(claim) == "contradicted"


@pytest.mark.parametrize("claim", ["The auxiliary loss improves accuracy.", "The auxiliary loss hurts perplexity."])
def test_each_clause_restated_is_supported(claim):
    assert _verdict(claim) == "supported"


def test_the_object_rule_needs_the_object_in_the_opposite_clause():
    assert not _pair_of_facts("The auxiliary loss hurts accuracy.", MIXED, ["improves", "hurts"])
    assert _pair_of_facts("The decoder weights are updated during fine-tuning.", "During fine-tuning the encoder weights are frozen while the decoder weights are updated.", ["frozen", "updated"])


def test_a_single_clause_opposite_is_unchanged():
    assert _verdict("Dropout improves accuracy.", "Dropout hurts accuracy.") == "contradicted"
