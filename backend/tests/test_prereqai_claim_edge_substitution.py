"""The claim verifier catches a one-term substitution at the start or end of a sentence (17 Dec audit task 12): "... computed with a sigmoid" against "... computed with a softmax" was
supported because the slot had shared terms on one side only. A slot at either edge now counts when at least EDGE_ANCHOR shared content terms restate the rest of the sentence in order and the
term sits in a noun slot (_noun_slot; at the start, the sentence's own first word). Synonyms, inflections, REWORDINGS and reorderings stay supported."""
import pytest

from backend.tutor.claim_support import SUPPORTED, assess

pytestmark = pytest.mark.prereqai
SUBSTITUTIONS = [("The attention weights over all keys of the input sequence are computed with a sigmoid.", "The attention weights over all keys of the input sequence are computed with a softmax."),
    ("Each expert in the sparse mixture layer is a standard feedforward block with a ReLU.", "Each expert in the sparse mixture layer is a standard feedforward block with a SwiGLU."),
    ("During supervised fine-tuning the policy model is optimised with the RMSprop optimizer.", "During supervised fine-tuning the policy model is optimised with the Adafactor optimizer."),
    ("In every layer the router assigns each token of the batch to the experts with a hash.", "In every layer the router assigns each token of the batch to the experts with a gate."),
    ("The key and value heads within each group are initialised by random projection.", "The key and value heads within each group are initialised by mean pooling."),
    ("In the summarization experiments the generated outputs of each policy are decoded with greedy decoding.", "In the summarization experiments the generated outputs of each policy are decoded with nucleus sampling."),
    ("The preference pairs collected for the dialogue task are labelled by crowdworkers.", "The preference pairs collected for the dialogue task are labelled by GPT-4."),
    ("Sigmoid normalises the attention scores of every query over all keys of the input sequence.", "Softmax normalises the attention scores of every query over all keys of the input sequence."),
    ("Classifiers estimate the reward of each completion given the prompt in the preference dataset.", "Annotators estimate the reward of each completion given the prompt in the preference dataset."),
]
CONTROLS = [("The attention weights over all keys of the input sequence are computed using a softmax.", "The attention weights over all keys of the input sequence are computed with a softmax."),
    ("Each expert in the sparse mixture layer is a standard feedforward block with SwiGLU activations.", "Each expert in the sparse mixture layer is a standard feedforward block with a SwiGLU activation."),
    ("The preference pairs collected for the dialogue task were labelled by crowdworkers.", "The preference pairs collected for the dialogue task are labelled by crowdworkers."),
    ("In the summarization experiments the generated outputs of each policy are sampled at a temperature of 1.0.", "In the summarization experiments the generated outputs of each policy are sampled at a temperature of 1.0."),
    ("During supervised fine-tuning the policy model is optimised with the Adam optimizer and then evaluated.", "During supervised fine-tuning the policy model is optimised with the Adam optimizer and then evaluated."),
    ("The router network selects two experts for every token at each layer.", "The router network chooses two experts for every token at each layer."),
    ("The reward model gives the policy a score that the method can then improve.", "The reward model gives the policy a score that the method can then enhance."),
    ("Softmax normalises the attention scores of every query over all keys.", "The attention scores of every query over all keys are normalised by softmax."),
]


@pytest.mark.parametrize("claim,passage", SUBSTITUTIONS)
def test_an_edge_slot_substitution_is_not_supported(claim, passage):
    (row,) = assess(claim, [passage])
    assert row["verdict"] != SUPPORTED, row


@pytest.mark.parametrize("claim,passage", CONTROLS)
def test_edge_rewordings_inflections_and_reorderings_stay_supported(claim, passage):
    (row,) = assess(claim, [passage])
    assert row["verdict"] == SUPPORTED, row


def test_the_reason_names_both_terms():
    (row,) = assess(*SUBSTITUTIONS[0][:1], [SUBSTITUTIONS[0][1]])
    assert "'sigmoid'" in row["reason"] and "'softmax'" in row["reason"]
