"""A claim that uses the passage's words with the roles exchanged (the two sides of a contrast, the ends of "from A to B", the clauses of an opposed pair, the agent and object of a verb) is not
supported; the same claim in the passage's order, or a plain paraphrase, still is. Development cases written by an AI assistant (14 Dec 2026 audit probe): not validation data."""
import pytest

from backend.tutor import claim_support as cs

pytestmark = pytest.mark.prereqai

CASES = [  # (passage, swapped claim, claim in the passage's order)
    ("Grouped-query attention shares keys and values across groups of heads, not across all heads.",
     "Grouped-query attention shares keys and values across all heads, not across groups of heads.",
     "Grouped-query attention shares keys and values across groups of heads, not across all heads."),
    ("DPO optimises the policy rather than a separate reward model.", "DPO optimises a separate reward model rather than the policy.", "DPO optimises the policy rather than a separate reward model."),
    ("The method uses relative positions instead of absolute positions.", "The method uses absolute positions instead of relative positions.", "The method uses relative positions instead of absolute positions."),
    ("The method improves accuracy on arithmetic tasks but not on commonsense tasks.", "The method improves accuracy on commonsense tasks but not on arithmetic tasks.",
     "The method improves accuracy on arithmetic tasks but not on commonsense tasks."),
    ("Uptraining converts a multi-head checkpoint to a grouped-query checkpoint.", "Uptraining converts a grouped-query checkpoint to a multi-head checkpoint.",
     "Uptraining converts a multi-head checkpoint to a grouped-query checkpoint."),
    ("The number of key heads was reduced from 64 heads to 8 heads.", "The number of key heads was reduced from 8 heads to 64 heads.", "The number of key heads was reduced from 64 heads to 8 heads."),
    ("Dropout is used only during training and is disabled at inference time.", "Dropout is used only during inference and is disabled at training time.",
     "Dropout is used only during training and is disabled at inference time."),
    ("The reward model scores the policy samples during training.", "The policy samples score the reward model during training.", "The reward model scores the policy samples during training."),
    ("The teacher model supervises the student model on unlabeled data.", "The student model supervises the teacher model on unlabeled data.",
     "The teacher model supervises the student model on unlabeled data."),
    ("The encoder feeds the decoder through cross-attention.", "The decoder feeds the encoder through cross-attention.", "The encoder feeds the decoder through cross-attention."),
    ("The router assigns each token to two experts, not to every expert.", "The router assigns each token to every expert, not to two experts.", "The router assigns each token to two experts, not to every expert."),
    ("Chain-of-thought prompting helps large models rather than small models.", "Chain-of-thought prompting helps small models rather than large models.",
     "Chain-of-thought prompting helps large models rather than small models."),
]
PARAPHRASES = [
    ("The reward model scores the policy samples during training.", "The policy samples are scored by the reward model during training."),
    ("Dropout is used only during training and is disabled at inference time.", "Dropout is disabled at inference time."),
    ("Dropout is used only during training.", "During training, dropout is used."),
    ("Uptraining converts a multi-head checkpoint to a grouped-query checkpoint.", "A multi-head checkpoint is converted by uptraining to a grouped-query checkpoint."),
]


def _verdict(passage, claim):
    (item,) = cs.assess(claim, [passage])
    return item["verdict"]


@pytest.mark.parametrize("passage,swapped,kept", CASES)
def test_a_swapped_claim_is_contradicted_and_the_kept_order_supported(passage, swapped, kept):
    assert _verdict(passage, swapped) == cs.CONTRADICTED
    assert _verdict(passage, kept) == cs.SUPPORTED


@pytest.mark.parametrize("passage,claim", PARAPHRASES)
def test_a_paraphrase_in_another_order_is_still_supported(passage, claim):
    assert _verdict(passage, claim) == cs.SUPPORTED
