"""A claim that says a thing is what the passage says it is not, by a prefix (efficient/inefficient, biased/unbiased, linear/non-linear, model-free/model-based), is contradicted; the same words about two things, a negation that restates the prefix, and words whose prefix is no negation are not."""
import pytest

from backend.tutor import claim_support as cs

pytestmark = pytest.mark.prereqai

PAIRS = [("significant", "insignificant"), ("efficient", "inefficient"), ("dependent", "independent"), ("model-free", "model-based"), ("gradient-based", "gradient-free"), ("consistent", "inconsistent"), ("accurate", "inaccurate"),
         ("bounded", "unbounded"), ("normalized", "unnormalized"), ("biased", "unbiased"), ("parametric", "non-parametric"), ("linear", "nonlinear"), ("linear", "non-linear"), ("reliable", "unreliable"), ("weighted", "unweighted"),
         ("correlated", "uncorrelated"), ("precise", "imprecise"), ("regular", "irregular"), ("relevant", "irrelevant")]


def verdict(claim, passage):
    return cs.assess(claim, [passage])[0]["verdict"]


@pytest.mark.parametrize("one, other", PAIRS + [(b, a) for a, b in PAIRS])
def test_the_prefixed_opposite_is_contradicted_in_both_directions(one, other):
    assert verdict(f"The proposed estimator is {one} across all tasks.", f"The proposed estimator is {other} across all tasks.") == "contradicted"
    assert verdict(f"The proposed estimator is {one} across all tasks.", f"The proposed estimator is {one} across all tasks.") == "supported"


@pytest.mark.parametrize("claim, passage", [
    ("The difference is not significant across tasks.", "The difference is insignificant across tasks."),
    ("The labels are not reliable for long documents.", "The labels are unreliable for long documents."),
    ("The difference is significant across tasks.", "The difference is not insignificant across tasks."),
])
def test_a_negation_that_says_what_the_prefix_says_is_supported(claim, passage):
    assert verdict(claim, passage) == "supported"


def test_negating_the_passages_own_word_is_still_contradicted():
    assert verdict("The difference is not significant across tasks.", "The difference is significant across tasks.") == "contradicted"


@pytest.mark.parametrize("claim, passage", [
    ("Efficient attention lowers the memory cost of the decoder.", "Efficient attention lowers the memory cost of the inefficient decoder."),  # the passage uses both words
    ("The gradient estimator is unbiased.", "The biased gate selects experts, and the gradient estimator is unbiased."),
    ("The reward model is accurate on the test prompts.", "The reward model is accurate and the inaccurate labels of the test prompts are dropped."),
])
def test_a_passage_that_uses_both_words_is_not_opposed(claim, passage):
    assert verdict(claim, passage) != "contradicted"


def test_words_about_two_different_things_are_not_opposed():
    assert cs._prefix_clash("The routing weights are normalized before the sum.", "The routing scores are unnormalized before the sum.") is None
    assert cs._prefix_clash("The routing weights are normalized before the sum.", "The routing weights are unnormalized before the sum.") == ("normalized", "unnormalized", False)


@pytest.mark.parametrize("word", ["invariant", "unique", "uniform", "important", "instance", "indifferent", "until", "input", "impact", "inform", "union", "understanding"])
def test_a_prefix_that_is_part_of_the_word_opposes_nothing(word):
    assert cs._prefix_opposites(word) == ""
