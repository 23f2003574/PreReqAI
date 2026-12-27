"""A proportion and the percentage the passage prints are one figure (audit 28 Dec 2026): "Mixtral 8x7B scores 0.706 on MMLU" was contradicted by the row's "MMLU: 70.6%", and
"an accuracy of 0.706" got no verdict against "an accuracy of 70.6%". Only a figure the passages print as a percentage is matched, so counts and plain scores are never scaled."""
import pytest

from backend.tutor.claim_support import assess

pytestmark = pytest.mark.prereqai

ROW = "Table 2 (Table 2: Comparison of Mixtral with Llama.) row Mixtral 8x7B: MMLU: 70.6%; GSM8K: 74.4%"
PAIRED = "Table 2 (Table 2: Standard prompting versus chain of thought prompting.) row PaLM 540B: GSM8K (standard / CoT): 17.9 56.9"


@pytest.mark.parametrize("claim, passage, expected", [
    ("Mixtral 8x7B scores 0.706 on MMLU.", ROW, "supported"),
    ("The model reaches an accuracy of 0.706 on MMLU.", "The model reaches an accuracy of 70.6% on MMLU.", "supported"),
    ("The dropout rate is 0.1.", "The dropout rate is 10%.", "supported"),
])
def test_a_proportion_matches_its_percentage(claim, passage, expected):
    assert assess(claim, [passage])[0]["verdict"] == expected


@pytest.mark.parametrize("claim, passage, expected", [
    ("Mixtral 8x7B scores 0.71 on MMLU.", ROW, "contradicted"),
    ("Mixtral 8x7B scores 0.744 on MMLU.", ROW, "contradicted"),
    ("The model reaches an accuracy of 0.71 on MMLU.", "The model reaches an accuracy of 70.6% on MMLU.", "contradicted"),
    ("PaLM 540B scores 0.569 on GSM8K with CoT.", PAIRED, "contradicted"),  # a plain score, not a percentage: never scaled
    ("The dropout rate is 0.1.", "The dropout rate is 0.1.", "supported"),
])
def test_other_figures_and_plain_scores_are_not_scaled(claim, passage, expected):
    assert assess(claim, [passage])[0]["verdict"] == expected
