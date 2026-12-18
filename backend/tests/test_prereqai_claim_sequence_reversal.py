"""The claim verifier catches reversed temporal and training-phase order (18 Dec audit task 8): "trained first with supervised learning and then with RL" against the same sentence with the two phases
swapped, "A before B" against "B before A", "A followed by B" against "B followed by A". The earlier and later step are read from the connective and aligned by their words; the mirrored wording of one
ordering ("B after A" for "A before B") and sentences that order nothing stay supported. The first reversal is the audit's; the rest were written after the rule."""
import pytest

from backend.tutor.claim_support import CONTRADICTED, SUPPORTED, assess

pytestmark = pytest.mark.prereqai
REVERSALS = [
    ("The model is trained first with supervised learning and then with RL.", "The model is trained first with RL and then with supervised learning."),
    ("The reward model is trained before the policy.", "The reward model is trained after the policy."),
    ("Pretraining is followed by fine-tuning.", "Fine-tuning is followed by pretraining."),
    ("The data is filtered and then deduplicated.", "The data is deduplicated and then filtered."),
    ("Supervised fine-tuning comes before preference optimization.", "Preference optimization is run before supervised fine-tuning."),
    ("The encoder runs first, then the decoder.", "The decoder runs first, then the encoder."),
    ("The policy is first trained with SFT, afterwards with PPO.", "The policy is first trained with PPO, afterwards with SFT."),
    ("Tokens are embedded before attention is applied.", "Attention is applied before tokens are embedded."),
    ("Sampling happens after scoring.", "Scoring happens after sampling."),
    ("The model is first pretrained on text and then fine-tuned on code.", "The model is first pretrained on code and then fine-tuned on text."),
]
CONTROLS = [
    ("The model is trained first with RL and then with supervised learning.", "The model is trained first with RL and then with supervised learning."),
    ("Pretraining is followed by fine-tuning.", "Fine-tuning follows pretraining."),
    ("The reward model is trained before the policy.", "The reward model is trained before the policy."),
    ("The data is filtered and then deduplicated.", "The data is first filtered and then deduplicated."),
    ("The model is trained for 3 epochs and evaluated after each.", "The model is trained for 3 epochs and evaluated after each epoch."),
    ("The encoder runs first, then the decoder.", "The encoder runs first, then the decoder, on every batch."),
    ("Attention is applied after tokens are embedded.", "Tokens are embedded before attention is applied."),
    ("Sampling happens before scoring.", "Scoring happens after sampling."),
    ("Supervised fine-tuning comes before preference optimization.", "Supervised fine-tuning comes before preference optimization."),
    ("The model is first pretrained on text and then fine-tuned on code.", "The model is first pretrained on text and then fine-tuned on code."),
]


@pytest.mark.parametrize("claim, passage", REVERSALS)
def test_two_steps_in_the_opposite_order_are_contradicted(claim, passage):
    result = assess(claim, [passage])[0]
    assert result["verdict"] == CONTRADICTED, result


@pytest.mark.parametrize("claim, passage", CONTROLS)
def test_the_same_order_in_any_wording_stays_supported(claim, passage):
    result = assess(claim, [passage])[0]
    assert result["verdict"] == SUPPORTED, result
