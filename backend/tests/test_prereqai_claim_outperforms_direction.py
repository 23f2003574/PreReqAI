""""Better/worse than" and the outperform verbs are one comparison (audit 27 Dec 2026): "The model performs worse than GPT-3.5." against "The model outperforms GPT-3.5." was only
insufficient evidence and "performs better than" was not supported. Outperform, surpass, beat and exceed read as better than; underperform and trail as worse than."""
import pytest

from backend.tutor.claim_support import assess

pytestmark = pytest.mark.prereqai


def verdict(claim, passage):
    return assess(claim, [passage])[0]["verdict"]


@pytest.mark.parametrize("claim, passage, expected", [
    ("The model performs worse than GPT-3.5.", "The model outperforms GPT-3.5.", "contradicted"),
    ("The model performs better than GPT-3.5.", "The model outperforms GPT-3.5.", "supported"),
    ("The model performs worse than GPT-3.5.", "The model surpasses GPT-3.5.", "contradicted"),
    ("The model performs better than GPT-3.5.", "The model exceeds GPT-3.5.", "supported"),
    ("The model beats GPT-3.5.", "The model trails GPT-3.5.", "contradicted"),
    ("The model performs better than GPT-3.5.", "The model underperforms GPT-3.5.", "contradicted"),
    ("The model performs worse than GPT-3.5.", "The model underperforms GPT-3.5.", "supported"),
])
def test_the_direction_of_a_performance_comparison_decides(claim, passage, expected):
    assert verdict(claim, passage) == expected


def test_a_different_compared_model_is_not_evidence():
    assert verdict("The model outperforms GPT-3.5.", "The model performs worse than Llama 2.") == "insufficient_evidence"
    assert verdict("The model performs better than GPT-4.", "The model outperforms GPT-3.5.") != "supported"


def test_swapped_sides_are_still_a_reversal():
    assert verdict("GPT-3.5 performs better than the model.", "The model outperforms GPT-3.5.") == "contradicted"
