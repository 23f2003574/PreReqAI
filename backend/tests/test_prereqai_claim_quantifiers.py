"""A claim that makes universal what the passage states for part ("most" -> "all", "two of eight" -> "every", "usually" -> "always") is not supported; weakening the passage, or keeping its
quantifier, still is. Development cases written by an AI assistant (14 Dec 2026 audit probe): not validation data."""
import pytest

from backend.tutor import claim_support as cs

pytestmark = pytest.mark.prereqai

STRENGTHENED = [
    ("Some attention heads attend to the previous token.", "All attention heads attend to the previous token."),
    ("Most layers use grouped-query attention in the model.", "Every layer uses grouped-query attention in the model."),
    ("A few experts receive the largest share of routed tokens.", "All experts receive the largest share of routed tokens."),
    ("Two of eight experts process each token in the layer.", "Every expert processes each token in the layer."),
    ("Chain-of-thought prompting usually improves accuracy on arithmetic benchmarks.", "Chain-of-thought prompting always improves accuracy on arithmetic benchmarks."),
    ("Several annotators preferred the DPO summaries over the PPO summaries.", "All annotators preferred the DPO summaries over the PPO summaries."),
    ("Many tokens are routed to the same expert in consecutive positions.", "All tokens are routed to the same expert in consecutive positions."),
]
KEPT = [
    ("All attention heads attend to the previous token.", "Some attention heads attend to the previous token."),
    ("Some attention heads attend to the previous token.", "Some attention heads attend to the previous token."),
    ("Each head has its own query projection in the layer.", "Each head has its own query projection in the layer."),
    ("Most layers use grouped-query attention in the model.", "Most layers use grouped-query attention in the model."),
]


def _verdict(passage, claim):
    (item,) = cs.assess(claim, [passage])
    return item["verdict"]


@pytest.mark.parametrize("passage,claim", STRENGTHENED)
def test_a_universal_claim_over_a_partial_passage_is_not_supported(passage, claim):
    assert _verdict(passage, claim) != cs.SUPPORTED


@pytest.mark.parametrize("passage,claim", KEPT)
def test_a_weakened_or_kept_quantifier_is_supported(passage, claim):
    assert _verdict(passage, claim) == cs.SUPPORTED
