"""Frozen and updated are states of one subject (23 Dec 2026). "The encoder weights are frozen during fine-tuning while the decoder weights are updated." states one fact about each part, so "The decoder weights are
updated during fine-tuning." is supported; before, it was contradicted as "the opposite (frozen/updated)", and then as encoder/decoder. The same subject in the other state is still contradicted."""
import pytest

from backend.tutor.claim_support import assess

pytestmark = pytest.mark.prereqai
BOTH = "The encoder weights are frozen during fine-tuning while the decoder weights are updated."


def verdict(claim, passage):
    return assess(claim, [passage])[0]["verdict"]


@pytest.mark.parametrize("claim", ["The decoder weights are updated during fine-tuning.", "The encoder weights are frozen during fine-tuning."])
def test_each_part_in_its_own_state_is_supported(claim):
    assert verdict(claim, BOTH) == "supported"


@pytest.mark.parametrize("claim", ["The decoder weights are frozen during fine-tuning.", "The encoder weights are updated during fine-tuning."])
def test_a_part_in_the_other_state_is_contradicted(claim):
    assert verdict(claim, BOTH) == "contradicted"


@pytest.mark.parametrize("claim, passage", [
    ("The model weights are frozen during fine-tuning.", "The model weights are updated during fine-tuning."),
    ("The embeddings are frozen during training.", "The embeddings are updated during training."),
    ("The encoder weights are trainable.", "The encoder weights are frozen."),
    ("The pretrained weights are updated during fine-tuning.", "The pretrained weights are frozen during fine-tuning."),
])
def test_the_same_subject_in_opposite_states_is_contradicted(claim, passage):
    assert verdict(claim, passage) == "contradicted"


def test_a_frozen_part_does_not_contradict_an_updated_whole_of_another_name():
    assert verdict("The adapter weights are updated during fine-tuning.", "The base model weights are frozen during fine-tuning and only the adapter weights are updated.") == "supported"


def test_the_encoder_alone_still_opposes_the_decoder():
    assert verdict("The decoder attends to the input tokens.", "The encoder attends to the input tokens.") == "contradicted"
