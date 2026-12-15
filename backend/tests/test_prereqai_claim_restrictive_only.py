"""A claim that restricts what the passage states generally ("at only the first layer", "on arithmetic benchmarks only", "Only the encoder") is not supported; a passage that itself says "only", or
a claim whose "only" is not a restriction ("not only", "only 8"), still is. Development cases written by an AI assistant (15 Dec 2026 audit probe): not validation data."""
import pytest

from backend.tutor import claim_support as cs

pytestmark = pytest.mark.prereqai

RESTRICTED = [
    ("Mixtral routes each token to two experts at every layer.", "Mixtral routes each token to two experts at only the first layer."),
    ("The model was evaluated on arithmetic and commonsense benchmarks.", "The model was evaluated on arithmetic benchmarks only."),
    ("The encoder and decoder share the embedding matrix in the model.", "Only the encoder uses the embedding matrix in the model."),
    ("Fine-tuning updates all parameters of the pretrained model.", "Fine-tuning updates only the final layer of the pretrained model."),
]
KEPT = [
    ("Dropout is applied only during training of the model.", "Dropout is applied only during training of the model."),
    ("Only the encoder uses the embedding matrix in the model.", "Only the encoder uses the embedding matrix in the model."),
    ("The model is trained not only on arithmetic benchmarks but on commonsense benchmarks.", "The model is trained not only on arithmetic benchmarks but on commonsense benchmarks."),
    ("Each token is routed to 8 experts in the layer.", "Each token is routed to only 8 experts in the layer."),
]


@pytest.mark.parametrize(("passage", "claim"), RESTRICTED)
def test_a_restriction_the_passage_does_not_state_is_not_supported(passage, claim):
    assert cs.assess(claim, [passage])[0]["verdict"] != "supported"


@pytest.mark.parametrize(("passage", "claim"), KEPT)
def test_a_restriction_the_passage_states_or_a_non_restrictive_only_stays_supported(passage, claim):
    assert cs.assess(claim, [passage])[0]["verdict"] == "supported"
