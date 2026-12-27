"""A comparison claim is read against the passage's comparison on the same benchmark (audit 28 Dec 2026): "The model performs better than GPT-3.5 on MMLU." was supported by "The model
outperforms GPT-3.5 on code but underperforms it on MMLU.", because only the sentence's first comparison was read and "on MMLU" was dropped from it."""
import pytest

from backend.tutor.claim_support import assess

pytestmark = pytest.mark.prereqai

MIXED = "The model outperforms GPT-3.5 on code but underperforms it on MMLU."


@pytest.mark.parametrize("claim, passage, expected", [
    ("The model performs better than GPT-3.5 on MMLU.", MIXED, "contradicted"),
    ("The model performs better than GPT-3.5 on code.", MIXED, "supported"),
    ("The model performs worse than GPT-3.5 on MMLU.", MIXED, "supported"),
    ("The model outperforms GPT-3.5 on MMLU.", "The model outperforms GPT-3.5 on code.", "insufficient_evidence"),
])
def test_the_comparison_on_the_claims_benchmark_decides(claim, passage, expected):
    assert assess(claim, [passage])[0]["verdict"] == expected


@pytest.mark.parametrize("claim, passage, expected", [
    ("The model performs better than GPT-3.5.", "The model outperforms GPT-3.5.", "supported"),
    ("The model performs worse than GPT-3.5.", "The model outperforms GPT-3.5.", "contradicted"),
    ("GPT-3.5 outperforms the model.", "The model outperforms GPT-3.5.", "contradicted"),
])
def test_unscoped_comparisons_are_unchanged(claim, passage, expected):
    assert assess(claim, [passage])[0]["verdict"] == expected
