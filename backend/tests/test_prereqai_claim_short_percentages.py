"""A short sentence that states a percentage is a claim, and the percentage rules check it (23 Dec 2026). Before, "The win rate is 61%." and "Accuracy rose to 70%." produced no claim at all, so nothing was checked."""
import pytest

from backend.tutor.claim_support import assess, claims_of

pytestmark = pytest.mark.prereqai
WIN = "DPO has a win rate of 58% against the reference summaries."


@pytest.mark.parametrize("sentence", ["The win rate is about 61%.", "Accuracy increased from 60% to 70%.", "Accuracy rose to 70%.", "The win rate is 61%."])
def test_a_short_percentage_sentence_is_a_claim(sentence):
    assert claims_of(sentence) == [sentence]


@pytest.mark.parametrize("sentence", ["It is 5%.", "Thanks.", "Is the win rate 61%?"])
def test_a_percentage_with_too_few_terms_or_a_question_is_not(sentence):
    assert claims_of(sentence) == []


@pytest.mark.parametrize("claim, passage", [
    ("The win rate is 61%.", WIN),
    ("The win rate is about 70%.", WIN),
    ("Accuracy rose to 70%.", "Accuracy rose to 55% with chain-of-thought prompting."),
])
def test_a_different_percentage_is_contradicted(claim, passage):
    assert assess(claim, [passage])[0]["verdict"] == "contradicted"


@pytest.mark.parametrize("claim, passage", [
    ("The win rate is 58%.", WIN),
    ("The win rate is about 61%.", "DPO has a win rate of about 61% against the reference summaries."),
    ("Accuracy increased from 60% to 70%.", "Accuracy increased from 60% to 70% with chain-of-thought prompting."),
])
def test_the_stated_percentage_is_supported(claim, passage):
    assert assess(claim, [passage])[0]["verdict"] == "supported"


def test_a_percentage_of_something_else_is_not_a_contradiction():
    assert assess("The win rate is 61%.", ["Accuracy is 58% on GSM8K."])[0]["verdict"] == "insufficient_evidence"
