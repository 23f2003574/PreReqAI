"""A verb that states an absence ("avoids fitting X", "bypasses X") is the same negation as "does not require X": the true paraphrase is not a polarity clash, the opposite claim still is.
Development cases written by an AI assistant (20 Dec 2026 audit probe): not validation data."""
import pytest

from backend.tutor import claim_support as cs

pytestmark = pytest.mark.prereqai

SUPPORTED = [
    ('DPO avoids fitting a reward model.', 'DPO does not require fitting a reward model.'),
    ('DPO avoids fitting an explicit reward model.', 'Our DPO method does not require fitting a reward model explicitly.'),
    ('The method avoids sampling from the policy during fine-tuning.', 'The method does not need sampling from the policy during fine-tuning.'),
    ('DPO bypasses reinforcement learning.', 'DPO does not use reinforcement learning.'),
    ('DPO does not avoid fitting a reward model.', 'DPO requires fitting a reward model.'),
]
CONTRADICTED = [
    ('DPO requires fitting a reward model.', 'DPO does not require fitting a reward model.'),
    ('DPO avoids fitting a reward model.', 'DPO requires fitting a reward model.'),
    ('The method avoids sampling during fine-tuning.', 'The method requires sampling during fine-tuning.'),
    ('DPO does not avoid fitting a reward model.', 'DPO avoids fitting a reward model.'),
    ('The method needs a separate reward model.', 'The method does not require a separate reward model.'),
    ('DPO bypasses reinforcement learning.', 'DPO relies on reinforcement learning.'),
]


@pytest.mark.parametrize("claim,passage", SUPPORTED)
def test_an_equivalent_negation_is_supported(claim, passage):
    assert cs.assess(claim, [passage])[0]["verdict"] == "supported"


@pytest.mark.parametrize("claim,passage", CONTRADICTED)
def test_the_opposite_polarity_is_contradicted(claim, passage):
    assert cs.assess(claim, [passage])[0]["verdict"] == "contradicted"


def test_a_negating_verb_and_an_explicit_negation_cancel():
    assert cs._negated("DPO avoids fitting a reward model.") and not cs._negated("DPO does not avoid fitting a reward model.")
