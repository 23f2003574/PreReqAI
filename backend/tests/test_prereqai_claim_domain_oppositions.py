"""A claim that gives one role, datum or objective of a network to its opposite (encoder/decoder, preferred/rejected, requires/removes the need, closer/further...) is contradicted; a passage that names the two
side by side does not oppose them, and a faithful restatement stays supported. Development cases written by an AI assistant (15 Dec 2026 audit probe): not validation data."""
import pytest

from backend.tutor import claim_support as cs

pytestmark = pytest.mark.prereqai

OPPOSED = [
    ("The encoder applies self-attention over the input sequence.", "The decoder applies self-attention over the input sequence."),
    ("DPO removes the need for a separate reward model during fine-tuning.", "DPO requires a separate reward model during fine-tuning."),
    ("The loss is computed on the preferred response only.", "The loss is computed on the rejected response only."),
    ("Attention weights are normalised with a softmax over the keys.", "Attention weights are normalised with a softmax over the queries."),
    ("Larger beta keeps the policy closer to the reference model.", "Larger beta moves the policy further from the reference model."),
    ("The reward is maximized with respect to the policy parameters.", "The reward is minimized with respect to the policy parameters."),
    ("The layer uses sparse attention over the previous tokens.", "The layer uses dense attention over the previous tokens."),
]
KEPT = [
    ("The encoder applies self-attention over the input sequence.", "The encoder applies self-attention over the input sequence."),
    ("The encoder and decoder both apply self-attention over their input sequences.", "The decoder applies self-attention over its input sequence."),
    ("Attention weights are normalised with a softmax over the keys and queries.", "Attention weights are normalised with a softmax over the keys."),
    ("The loss compares the preferred and rejected responses of each pair.", "The loss compares the rejected response with the preferred response of each pair."),
    ("DPO removes the need for a separate reward model during fine-tuning.", "DPO eliminates the need for a separate reward model during fine-tuning."),
]


@pytest.mark.parametrize(("passage", "claim"), OPPOSED)
def test_a_claim_that_swaps_in_the_opposite_word_is_contradicted(passage, claim):
    assert cs.assess(claim, [passage])[0]["verdict"] == "contradicted"


@pytest.mark.parametrize(("passage", "claim"), KEPT)
def test_a_restatement_or_a_coordinated_pair_stays_supported(passage, claim):
    assert cs.assess(claim, [passage])[0]["verdict"] == "supported"
