"""A claim that gives a thing the opposite state of the passage (stable/unstable, fine-tuned/frozen, human-written/model-generated, from scratch/pretrained, deterministic/stochastic, synchronous/asynchronous) is contradicted, and a claim that restates the passage in other words is still supported."""
import pytest

from backend.tutor import claim_support as cs

pytestmark = pytest.mark.prereqai

CONTRADICTED = [
    ("The language model weights are fine-tuned during adaptation.", "The language model weights are kept frozen during adaptation."),
    ("Training of the policy is stable across seeds.", "Training of the policy is unstable across seeds."),
    ("The dataset contains human-written summaries only.", "The dataset contains model-generated summaries only."),
    ("The model was trained from scratch on this corpus.", "The model was fine-tuned from a pretrained checkpoint on this corpus."),
    ("The method is deterministic at inference time.", "The method is stochastic at inference time."),
    ("Workers update the parameters synchronous with every step.", "Workers update the parameters asynchronous with every step."),
]
SUPPORTED = [
    ("The model weights are kept frozen during adaptation.", "The model weights are frozen during adaptation."),
    ("Training of the policy is unstable across seeds.", "Training of the policy is unstable across seeds."),
    ("The dataset contains human-written summaries only.", "The dataset contains human-written summaries only."),
]
NOT_CONTRADICTED = [
    ("The policy weights are fine-tuned during adaptation.", "The policy weights are fine-tuned while the reference weights are kept frozen."),
]


@pytest.mark.parametrize("claim,passage", CONTRADICTED)
def test_the_opposite_state_is_contradicted(claim, passage):
    assert cs.assess(claim, [passage])[0]["verdict"] == "contradicted"


@pytest.mark.parametrize("claim,passage", SUPPORTED)
def test_the_same_state_is_supported(claim, passage):
    assert cs.assess(claim, [passage])[0]["verdict"] == "supported"


@pytest.mark.parametrize("claim,passage", NOT_CONTRADICTED)
def test_two_states_for_two_different_things_are_not_a_contradiction(claim, passage):
    result = cs.assess(claim, [passage])
    assert not result or result[0]["verdict"] != "contradicted"
