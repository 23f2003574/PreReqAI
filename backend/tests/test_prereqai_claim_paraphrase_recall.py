"""True paraphrases of a stated quantity are supported (context length / context size, "lasts for N steps" / "train for N steps", "eight" / "8") and the same paraphrase with another number stays contradicted.
Development cases written by an AI assistant (20 Dec 2026 audit probe): not validation data; the held-out claim set was not consulted while writing them."""
import pytest

from backend.tutor import claim_support as cs

pytestmark = pytest.mark.prereqai

SUPPORTED = [
    ('Context length is 32k tokens.', 'Mixtral handles a context size of 32k tokens.'),
    ('Training lasts for 150 steps.', 'We train for 150 steps in total.'),
    ('Each layer has eight experts.', 'Each layer has 8 experts.'),
    ('The context size is 8k tokens.', 'The model supports a context length of 8k tokens.'),
    ('Every layer has eight experts.', 'Each layer has 8 experts.'),
]
CONTRADICTED = [
    ('Context length is 16k tokens.', 'Mixtral handles a context size of 32k tokens.'),
    ('Training lasts for 100 steps.', 'We train for 150 steps in total.'),
    ('The model has sixteen experts per layer.', 'Each layer has 8 experts.'),
]


@pytest.mark.parametrize("claim,passage", SUPPORTED)
def test_a_true_paraphrase_is_supported(claim, passage):
    assert cs.assess(claim, [passage])[0]["verdict"] == "supported"


@pytest.mark.parametrize("claim,passage", CONTRADICTED)
def test_the_paraphrase_with_another_number_is_contradicted(claim, passage):
    assert cs.assess(claim, [passage])[0]["verdict"] == "contradicted"
