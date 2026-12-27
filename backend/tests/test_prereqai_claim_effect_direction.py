"""The direction of an effect is checked (audit 24 Dec 2026): "improves accuracy" against "hurts accuracy" (or worsens), "helps" against "harms" and "collapses during training"
against "remains stable during training" were SUPPORTED. An effect stated for another object, or in another clause of a sentence with two effects, is no contradiction."""
import pytest

from backend.tutor.claim_support import assess

pytestmark = pytest.mark.prereqai


def verdict(claim, passage):
    found = assess(claim, [passage])
    return found[0]["verdict"] if found else None


@pytest.mark.parametrize("claim, passage", [
    ("The auxiliary loss improves accuracy.", "The auxiliary loss hurts accuracy."),
    ("The auxiliary loss improves accuracy.", "The auxiliary loss worsens accuracy."),
    ("The auxiliary loss hurts accuracy.", "The auxiliary loss improves accuracy."),
    ("The auxiliary loss helps generalization.", "The auxiliary loss harms generalization."),
    ("Load balancing helped the final accuracy.", "Load balancing harmed the final accuracy."),
    ("The router collapses during training.", "The router remains stable during training."),
])
def test_an_opposite_effect_on_the_same_thing_is_contradicted(claim, passage):
    assert verdict(claim, passage) == "contradicted"


@pytest.mark.parametrize("claim, passage", [
    ("The auxiliary loss improves accuracy.", "The auxiliary loss improves accuracy."),
    ("The auxiliary loss improves accuracy.", "The auxiliary loss hurts perplexity but improves accuracy."),
    ("The auxiliary loss improves accuracy.", "The auxiliary loss degrades perplexity but improves accuracy."),
    ("The router remains stable during training.", "The router remains stable during training."),
])
def test_the_same_effect_is_supported(claim, passage):
    assert verdict(claim, passage) == "supported"


@pytest.mark.parametrize("claim, passage", [
    ("The auxiliary loss improves accuracy.", "The auxiliary loss hurts throughput."),
    ("The auxiliary loss helps generalization.", "Dropout harms generalization."),
])
def test_an_effect_on_another_object_or_of_another_subject_is_not_a_contradiction(claim, passage):
    assert verdict(claim, passage) != "contradicted"


def test_the_existing_improves_degrades_pair_is_unchanged():
    assert verdict("The auxiliary loss improves accuracy.", "The auxiliary loss degrades accuracy.") == "contradicted"
