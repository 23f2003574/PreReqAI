""""worse" is a comparative, not a negation (audit 26 Dec 2026): _NEGATION held it (and "poorly"), so "Chain-of-thought prompting hurts small models." against the paper's "...smaller
models produce illogical chains and perform worse." read as a negated passage and was contradicted. "poorly" stays a negation: "generalizes poorly" restates "does not
generalize" (the reviewed paraphrase set pins it). Better against worse, well against poorly and "does not help" are unchanged."""
import pytest

from backend.tutor.claim_support import _NEGATION, assess

pytestmark = pytest.mark.prereqai
COT = "Chain-of-thought prompting only helps models of about 100B parameters; smaller models produce illogical chains and perform worse."


def _verdict(claim, passage):
    return assess(claim, [passage])[0]["verdict"]


def test_worse_is_no_negation():
    assert not _NEGATION.search("smaller models perform worse") and not _NEGATION.search("a worse result")
    assert _NEGATION.search("it does not help") and _NEGATION.search("it fails to converge")


def test_the_chain_of_thought_pair_is_not_contradicted():
    assert _verdict("Chain-of-thought prompting hurts small models.", COT) != "contradicted"


@pytest.mark.parametrize("claim, passage", [
    ("The model performs better than the baseline.", "The model performs worse than the baseline."),
    ("The model performs well on GSM8K.", "The model performs poorly on GSM8K."),
    ("Chain-of-thought prompting helps small models.", "Chain-of-thought prompting does not help small models."),
])
def test_opposites_and_real_negations_are_still_contradicted(claim, passage):
    assert _verdict(claim, passage) == "contradicted"


@pytest.mark.parametrize("claim", ["Chain-of-thought prompting does not help small models.", "The model performs poorly on GSM8K."])
def test_restating_the_passage_is_supported(claim):
    passage = "Chain-of-thought prompting does not help small models." if "help" in claim else "The model performs poorly on GSM8K."
    assert _verdict(claim, passage) == "supported"
