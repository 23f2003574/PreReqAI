"""A universal claim (all, every, each, both) about a noun is contradicted by a passage that restricts the same noun with "only the ..." (23 Dec 2026). Before, "All layers are updated during training." was
supported by "Only the last layer is updated during training.". "Only" meaning "merely", or restricting a different noun, is no conflict."""
import pytest

from backend.tutor.claim_support import assess

pytestmark = pytest.mark.prereqai


def verdict(claim, passage):
    return assess(claim, [passage])[0]["verdict"]


@pytest.mark.parametrize("claim, passage", [
    ("All layers are updated during training.", "Only the last layer is updated during training."),
    ("Both models are trained on the same data.", "Only the larger model is trained on the same data."),
    ("Every expert is used for each token.", "Only one expert is used for each token."),
    ("All the attention heads are pruned after training.", "Only the first two attention heads are pruned after training."),
])
def test_a_universal_claim_against_only_the_same_noun_is_contradicted(claim, passage):
    assert verdict(claim, passage) == "contradicted"


@pytest.mark.parametrize("claim, passage", [
    ("All layers are updated during training.", "All layers are updated during training."),
    ("All experts are trained on the same data.", "Only the router is trained separately, all experts are trained on the same data."),
    ("Only the last layer is updated during training.", "Only the last layer is updated during training."),
])
def test_matching_or_different_nouns_are_no_conflict(claim, passage):
    assert verdict(claim, passage) == "supported"


def test_only_meaning_merely_is_not_a_restriction():
    assert verdict("All tokens are routed to two experts.", "Mixtral only uses 13B active parameters per token, and all tokens are routed to two experts.") == "supported"


def test_the_reason_quotes_the_restriction():
    reason = assess("All layers are updated during training.", ["Only the last layer is updated during training."])[0]["reason"]
    assert "all layers" in reason and "Only the last layer" in reason
