"""A true claim that restates one clause of a two-clause passage sentence is supported, even when another clause of that sentence uses the opposite word (training/inference, before/after,
frozen/updated). The same opposition inside the clause the claim restates is still a contradiction. Development cases written by an AI assistant (14 Dec 2026 audit probe): not validation data."""
import pytest

from backend.tutor import claim_support as cs

pytestmark = pytest.mark.prereqai

DROPOUT = "Dropout is used only during training and is disabled at inference time."
SOFTMAX = "Keys are computed before the softmax and values are mixed after the softmax."
FROZEN = "The model is frozen during evaluation but updated during training."
ROUTER = "The router sends more tokens to the first expert while the second expert receives fewer tokens."

TRUE = [(DROPOUT, "Dropout is disabled at inference time."), (DROPOUT, "Dropout is used during training."), (SOFTMAX, "Values are mixed after the softmax."),
        (SOFTMAX, "Keys are computed before the softmax."), (FROZEN, "The model is updated during training."), (FROZEN, "The model is frozen during evaluation.")]
FALSE = [(DROPOUT, "Dropout is disabled at training time."), (DROPOUT, "Dropout is used only during inference."), (SOFTMAX, "Values are mixed before the softmax."),
         (SOFTMAX, "Keys are computed after the softmax."), (FROZEN, "The model is updated during evaluation."), (FROZEN, "The model is frozen during training.")]


def _verdict(passage, claim):
    (item,) = cs.assess(claim, [passage])
    return item["verdict"]


@pytest.mark.parametrize("passage,claim", TRUE)
def test_a_claim_restating_one_clause_is_supported(passage, claim):
    assert _verdict(passage, claim) == cs.SUPPORTED


@pytest.mark.parametrize("passage,claim", FALSE)
def test_the_opposite_word_inside_the_restated_clause_is_still_a_contradiction(passage, claim):
    assert _verdict(passage, claim) != cs.SUPPORTED


def test_a_single_clause_passage_keeps_the_whole_sentence_rule():
    assert _verdict("Dropout is disabled at inference time.", "Dropout is disabled at training time.") == cs.CONTRADICTED
