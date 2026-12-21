"""A claim naming one prompting setting (zero-, one-, few-shot), one policy regime (on- or off-policy) or one granularity (per token, per sequence...) where the passage names another is contradicted; a passage naming both, or the same one, is not."""
import pytest

from backend.tutor import claim_support as cs

pytestmark = pytest.mark.prereqai

CONTRADICTED = [
    ("The model was evaluated in the zero-shot setting on all benchmarks.", "The model was evaluated in the few-shot setting on all benchmarks."),
    ("Prompts are given in the one-shot format for all tasks.", "Prompts are given in the five-shot format for all tasks."),
    ("The model was evaluated in the few-shot setting on all benchmarks.", "The model was evaluated in the zero-shot setting on all benchmarks."),
    ("The policy is trained with on-policy samples.", "The policy is trained with off-policy samples."),
    ("Experts are selected per token by the router.", "Experts are selected per sequence by the router."),
    ("The loss is normalised per layer in the encoder.", "The loss is normalised per batch in the encoder."),
]
SUPPORTED = [
    ("The policy is trained with off-policy samples.", "The policy is trained with off-policy samples."),
    ("Experts are selected per token by the router.", "Experts are selected per token by the router."),
]
NOT_CONTRADICTED = [
    ("The model was evaluated in the zero-shot setting on all benchmarks.", "The model was evaluated in the zero-shot and few-shot settings on all benchmarks."),
    ("Experts are selected per token by the router.", "Experts are selected per token and balanced per sequence by the router."),
]


@pytest.mark.parametrize("claim,passage", CONTRADICTED)
def test_the_other_setting_is_contradicted(claim, passage):
    assert cs.assess(claim, [passage])[0]["verdict"] == "contradicted"


@pytest.mark.parametrize("claim,passage", SUPPORTED)
def test_the_same_setting_is_supported(claim, passage):
    assert cs.assess(claim, [passage])[0]["verdict"] == "supported"


@pytest.mark.parametrize("claim,passage", NOT_CONTRADICTED)
def test_a_passage_naming_both_settings_is_not_a_contradiction(claim, passage):
    result = cs.assess(claim, [passage])
    assert not result or result[0]["verdict"] != "contradicted"
