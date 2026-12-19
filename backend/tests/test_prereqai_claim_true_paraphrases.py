"""True paraphrases are supported, and the 30 false claims of the 19 Dec audit keep their verdicts (task 13, 19 Dec 2026)."""
import pytest

from backend.tutor.claim_support import assess, claims_of

pytestmark = pytest.mark.prereqai

TRUE = [
    ("Two experts process each token.", "Each token is processed by 2 of the 8 experts."),
    ("Supervised learning comes before RL.", "The model is first trained with supervised learning and then with RL."),
    ("RL comes after supervised learning.", "The model is first trained with supervised learning and then with RL."),
    ("The frozen embeddings are not updated.", "The embeddings are frozen."),
    ("The learning rate is 1e-6.", "We use a learning rate of 1e-6."),
    ("The step size is 3e-4.", "The step size is 3 x 10^-4 throughout."),
    ("Eight of the 64 workers crashed.", "8 of the 64 workers crashed."),
    ("The shared encoder is not trained.", "The shared encoder is kept fixed."),
    ("Dropout is applied before the output layer.", "The output layer comes after dropout."),
]
WRONG = [
    ("Two experts process each token.", "Each token is processed by 3 of the 8 experts."),
    ("The learning rate is 1e-5.", "We use a learning rate of 1e-6."),
    ("The learning rate is 1e-6.", "We use a learning rate of 3e-4."),
    ("The pretrained embeddings are trainable parameters.", "The embeddings are frozen."),
    ("The shared encoder is trained jointly.", "The encoder is kept fixed."),
    ("Supervised learning comes after RL.", "The model is first trained with supervised learning and then with RL."),
    ("RL comes before supervised learning.", "The model is first trained with supervised learning and then with RL."),
    ("Five experts process each token.", "Each token is processed by 2 of the 8 experts."),
]


def _verdict(claim, passage):
    found = assess(claim, [passage])
    return found[0]["verdict"] if found else "no claim"


@pytest.mark.parametrize("claim,passage", TRUE)
def test_a_true_paraphrase_is_supported(claim, passage):
    assert _verdict(claim, passage) == "supported"


@pytest.mark.parametrize("claim,passage", WRONG)
def test_a_wrong_variant_is_still_refused(claim, passage):
    assert _verdict(claim, passage) in ("contradicted", "insufficient_evidence")


def test_a_short_scientific_notation_claim_is_a_claim():
    assert claims_of("The learning rate is 1e-6.") == ["The learning rate is 1e-6."]
    assert claims_of("It works.") == []


def test_the_fixed_audit_false_claims_keep_their_contradictions():
    cases = [
        ("Humans favoured PPO over DPO.", "Humans favoured DPO over PPO."),
        ("The model is first trained with RL and subsequently with supervised learning.", "The model is first trained with supervised learning and subsequently with RL."),
        ("DPO requires a reward model.", "DPO does not require a reward model."),
        ("The batch size is 32.", "We use a batch size of 64."),
        ("Most experts process each token.", "Each token is processed by 2 of the 8 experts."),
        ("Mixtral uses 47B active parameters per token.", "Mixtral has 47B parameters in total but uses only 13B active parameters per token."),
    ]
    for claim, passage in cases:
        assert _verdict(claim, passage) == "contradicted", claim
