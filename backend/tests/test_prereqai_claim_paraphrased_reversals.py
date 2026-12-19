"""Paraphrased comparative, preference and temporal reversals are contradicted, true restatements stay supported (task 12, 19 Dec 2026).
Independent of the claim sets in prereqai_eval: every case is a fresh sentence pair."""
import pytest

from backend.tutor.claim_support import assess

pytestmark = pytest.mark.prereqai

REVERSED = [
    ("Raters chose the baseline more often than our model.", "Raters chose our model more often than the baseline."),
    ("RL fine-tuning precedes supervised fine-tuning.", "Supervised fine-tuning precedes RL fine-tuning."),
    ("Supervised training follows the RL stage.", "The RL stage follows supervised training."),
    ("Mistral 7B is outperformed by Llama 2 13B.", "Mistral 7B outperforms Llama 2 13B."),
    ("Annotators picked summary A less often than summary B.", "Annotators picked summary A more often than summary B."),
    ("The small model is beaten by the large model.", "The small model beats the large model."),
    ("Pretraining comes after fine-tuning.", "Pretraining comes before fine-tuning."),
    ("The teacher was outperformed by the student.", "The teacher outperformed the student."),
]
TRUE = [
    ("Raters chose our model more often than the baseline.", "Raters chose our model more often than the baseline."),
    ("Raters chose the baseline less often than our model.", "Raters chose our model more often than the baseline."),
    ("Supervised fine-tuning precedes RL fine-tuning.", "Supervised fine-tuning precedes RL fine-tuning."),
    ("RL fine-tuning follows supervised fine-tuning.", "Supervised fine-tuning precedes RL fine-tuning."),
    ("The RL stage follows supervised training.", "The RL stage follows supervised training."),
    ("Supervised training precedes the RL stage.", "The RL stage follows supervised training."),
    ("Llama 2 13B is outperformed by Mistral 7B.", "Mistral 7B outperforms Llama 2 13B."),
    ("Mistral 7B is outperformed by Llama 2 13B.", "Llama 2 13B outperforms Mistral 7B."),
    ("Mistral 7B outperforms Llama 2 13B.", "Llama 2 13B is outperformed by Mistral 7B."),
    ("The student outperformed the teacher.", "The teacher was outperformed by the student."),
    ("Pretraining comes before fine-tuning.", "Pretraining comes before fine-tuning."),
    ("Fine-tuning comes after pretraining.", "Pretraining comes before fine-tuning."),
    ("The large model beats the small model.", "The small model is beaten by the large model."),
    ("Annotators picked summary A more often than summary B.", "Annotators picked summary A more often than summary B."),
    ("Annotators picked summary B less often than summary A.", "Annotators picked summary A more often than summary B."),
]


def _verdict(claim, passage):
    return assess(claim, [passage])[0]["verdict"]


@pytest.mark.parametrize("claim,passage", REVERSED)
def test_a_paraphrased_reversal_is_contradicted(claim, passage):
    assert _verdict(claim, passage) == "contradicted"


@pytest.mark.parametrize("claim,passage", TRUE)
def test_a_true_restatement_of_the_same_order_is_supported(claim, passage):
    assert _verdict(claim, passage) == "supported"
