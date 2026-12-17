"""The claim verifier catches reversed comparisons (17 Dec audit task 4): "A is simpler than B", "A outperforms B" and "A is closer to B than to C" against a passage sentence that
gives the same comparison with the two sides swapped are contradicted, with the comparison named. The rule aligns the two arguments structurally (model names with digits included);
it holds no list of particular comparisons. Same-order comparisons, paraphrases ("more simple", "less simple than" with the sides swapped), "as ... as" and quantities ("more than 8
heads") stay supported. The first five reversals are the audit's; the rest were written after the rule."""
import pytest

from backend.tutor.claim_support import CONTRADICTED, SUPPORTED, assess

pytestmark = pytest.mark.prereqai
REVERSALS = [("RLHF is simpler than DPO.", "DPO is simpler than RLHF."),("PPO is more stable than DPO.", "DPO is more stable than PPO."),
    ("Mistral 7B outperforms Llama 2 13B.", "Llama 2 13B outperforms Mistral 7B."),("Mixtral is faster than Llama 2 70B at inference.", "Llama 2 70B is faster than Mixtral at inference."),
    ("GQA is closer in quality to multi-query attention than to multi-head attention.", "GQA is closer in quality to multi-head attention than to multi-query attention."),
    ("Multi-query attention is faster than grouped-query attention at decoding.", "Grouped-query attention is faster than multi-query attention at decoding."),
    ("The SFT model is better than the PPO policy on summarization.", "The PPO policy is better than the SFT model on summarization."),
    ("GPT-3 175B exceeds PaLM 540B on GSM8K.", "PaLM 540B exceeds GPT-3 175B on GSM8K."),
    ("Sparse models are cheaper to serve than dense models of equal quality.", "Dense models are cheaper to serve than sparse models of equal quality."),
    ("Grouped-query attention is slower than multi-head attention.", "Grouped-query attention is faster than multi-head attention."),
    ("The reward model is less accurate than the policy.", "The reward model is more accurate than the policy."),
]
CONTROLS = [("DPO is simpler than RLHF.", "DPO is simpler than RLHF."),("DPO is more simple than RLHF.", "DPO is simpler than RLHF."),
    ("RLHF is less simple than DPO.", "DPO is simpler than RLHF."),("Mistral 7B outperforms Llama 2 13B on all benchmarks.", "Mistral 7B outperforms Llama 2 13B on all evaluated benchmarks."),
    ("Mistral 7B beats Llama 2 13B on all benchmarks.", "Mistral 7B outperforms Llama 2 13B on all benchmarks."),
    ("The model uses more than 8 attention heads in every layer.", "The model uses 12 attention heads in every layer."),
    ("GQA is almost as fast as multi-query attention.", "GQA is almost as fast as multi-query attention."),
    ("Mixtral is faster than Llama 2 70B at inference.", "Mixtral is faster than Llama 2 70B at inference, while matching its quality."),
    ("GQA is closer in quality to multi-head attention than to multi-query attention.", "GQA is closer in quality to multi-head attention than to multi-query attention."),
    ("Llama 2 13B is outperformed by Mistral 7B on all benchmarks.", "Mistral 7B outperforms Llama 2 13B on all benchmarks."),
]


@pytest.mark.parametrize("claim,passage", REVERSALS)
def test_a_reversed_comparison_is_not_supported(claim, passage):
    (row,) = assess(claim, [passage])
    assert row["verdict"] != SUPPORTED, row
    assert row["verdict"] == CONTRADICTED and ("comparison" in row["reason"] or "opposite" in row["reason"] or "reverses" in row["reason"]), row


@pytest.mark.parametrize("claim,passage", CONTROLS)
def test_a_comparison_that_keeps_its_sides_stays_supported(claim, passage):
    (row,) = assess(claim, [passage])
    assert row["verdict"] == SUPPORTED, row


def test_the_reason_names_the_two_sides():
    (row,) = assess("Mistral 7B outperforms Llama 2 13B.", ["Llama 2 13B outperforms Mistral 7B."])
    assert "the two sides of the comparison" in row["reason"] and "13b" in row["reason"] and "7b" in row["reason"]
