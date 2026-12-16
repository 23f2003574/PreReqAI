"""One-term substitutions are not supported (16 Dec audit task 5): a claim that copies its passage sentence except for one slot where it names something the passages never say
("validation set" for "test set", "sigmoid" for "softmax") is insufficient evidence, while rewordings, synonyms and reorderings stay supported. The substitution rule is structural
(claim_support._substitution aligns the two sentences' content terms); the controls below include two sets written after the rule to measure its false rejections."""
import pytest

from backend.prereqai_eval import answer_grounding
from backend.tutor.claim_support import _substitution, _synonym_map, assess

pytestmark = pytest.mark.prereqai

SUBSTITUTIONS = [("Results are reported on the validation set of GLUE benchmark tasks.", "Results are reported on the test set of GLUE benchmark tasks."),
("Attention weights are computed with a sigmoid over the scaled scores.", "Attention weights are computed with a softmax over the scaled scores."),
("Positional information is added with learned embeddings to the input tokens.", "Positional information is added with sinusoidal embeddings to the input tokens."),
("The reward model is trained on human preference comparisons between responses.", "The reward model is trained on synthetic preference comparisons between responses."),
("The experts are selected by a learned router for every token.", "The experts are selected by a random router for every token."),
("Longer chains of thought cause higher accuracy on arithmetic benchmarks.", "Longer chains of thought are correlated with higher accuracy on arithmetic benchmarks."),
("The model is trained with the Adam optimizer and a cosine schedule.", "The model is trained with the SGD optimizer and a cosine schedule."),
("The model keeps the top eight experts per token.", "The router keeps only the top two experts per token."),
("The loss updates the policy parameters only.", "The loss updates the reward parameters only."),
("The policy is randomly initialised before RL fine-tuning.", "The policy is initialised from the SFT model before RL fine-tuning."),
("The KL penalty encourages drift from the reference model.", "The KL penalty prevents drift from the reference model."),
]
CONTROLS = [("Results are reported on the test set of GLUE benchmark tasks.", "Results are reported on the test set of GLUE benchmark tasks."),
("The reward model is trained on human preference comparisons.", "We train the reward model on comparisons of responses ranked by human preference."),
("The router sends each token to two experts.", "For every token, the router selects two experts to process it."),
("Attention weights are computed with a softmax over the scaled scores.", "A softmax over the scaled dot-product scores gives the attention weights."),
("The policy is initialised from the SFT model.", "Before RL fine-tuning, the policy is initialised from the SFT model."),
("Dropout is applied to the output of each sub-layer.", "We apply dropout to the output of each sub-layer before it is added to the sub-layer input and normalized."),
("The router selects two experts for each token.", "For each token, a router network selects two experts to process the current state."),
("Key and value heads are shared within each group of query heads.", "Query heads are divided into groups, and each group shares a single key and value head."),
("Positional encodings are added to the input embeddings.", "We add positional encodings to the input embeddings at the bottom of the encoder and decoder stacks."),
("The model uses sinusoidal positional encodings.", "In this work, we use sine and cosine functions of different frequencies as sinusoidal positional encodings."),
("The reward model is trained on comparisons between two responses.", "The reward model is trained on pairs of responses where a human labeler picked the preferred one, giving comparisons between two responses."),
("The model employs a softmax over the scores.","The model uses a softmax over the scores."),
("The encoder contains six identical layers.","The encoder consists of six identical layers."),
("The method eliminates the need for a reward model.","The method removes the need for a reward model."),
("The authors evaluate the model on three benchmarks.","The authors test the model on three benchmarks."),
("Each expert is a standard feed-forward block.","Each expert is a regular feed-forward block."),
("The router picks two experts for every token.","The router selects two experts for every token."),
("The approach improves stability during training.","The approach enhances stability during training."),
("Dropout reduces overfitting in deep networks.","Dropout mitigates overfitting in deep networks."),
("The policy is optimized with a simple classification loss.","The policy is optimized with a straightforward classification loss."),
("The paper introduces a new attention variant.","The paper proposes a new attention variant."),
("The window size limits the attention span of each layer.","The window size restricts the attention span of each layer."),
("The model achieves strong results on reasoning tasks.","The model obtains strong results on reasoning tasks."),
("Grouped-query attention speeds up decoding.","Grouped-query attention accelerates decoding."),
("The dataset comprises human preference pairs.","The dataset contains human preference pairs."),
("The authors train the reward model on comparisons.","The authors fit the reward model on comparisons."),
("The authors describe a two-stage training recipe.","The authors outline a two-stage training recipe."),
("Mixtral routes each token to two experts at every layer.","Mixtral sends each token to two experts at every layer."),
("The loss compares the policy with the reference model.","The loss contrasts the policy with the reference model."),
("The benchmark consists of grade school math problems.","The benchmark is made of grade school math problems."),
("The approach requires no reward model during training.","The approach needs no reward model during training."),
("The model generates a chain of reasoning steps before the answer.","The model produces a chain of reasoning steps before the answer."),
("Sliding window attention lowers the memory cost of long sequences.","Sliding window attention reduces the memory cost of long sequences."),
("The critique is written by the model itself.","The critique is produced by the model itself."),
("The experiments demonstrate gains on arithmetic reasoning.","The experiments show gains on arithmetic reasoning."),
("Each group of query heads shares one key head.","Each set of query heads shares one key head."),]


@pytest.mark.parametrize("claim,passage", SUBSTITUTIONS)
def test_a_one_term_substitution_is_not_supported(claim, passage):
    assert assess(claim, [passage])[0]["verdict"] != "supported"


@pytest.mark.parametrize("claim,passage", CONTROLS)
def test_rewordings_synonyms_and_reorderings_stay_supported(claim, passage):
    assert assess(claim, [passage])[0]["verdict"] == "supported", assess(claim, [passage])[0]["reason"]


def test_the_reason_names_both_terms():
    reason = assess("Results are reported on the validation set of GLUE benchmark tasks.", ["Results are reported on the test set of GLUE benchmark tasks."])[0]
    assert reason["verdict"] == "insufficient_evidence" and "'validation'" in reason["reason"] and "'test'" in reason["reason"]


def test_a_rewording_that_moves_terms_or_a_verb_swap_is_not_a_substitution():
    synonyms = _synonym_map()
    assert _substitution("The reward model is trained on human preference comparisons.", "We train the reward model on comparisons of responses ranked by human preference.", set(), synonyms) is None
    assert _substitution("The critique is written by the model itself.", "The critique is produced by the model itself.", set(), synonyms) is None


def test_the_typed_verdict_gate_scores_do_not_drop():
    report = answer_grounding.evaluate_verdicts()
    assert report["supported_accepted"] >= 0.875 and report["unsupported_rejected"] == 1.0 and report["accuracy"] >= 0.91
