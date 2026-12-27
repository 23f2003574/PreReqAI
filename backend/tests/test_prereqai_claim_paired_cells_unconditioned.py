"""A figure claimed for a paired table cell without a prompting condition is checked against every value of the cell (audit 28 Dec 2026): "PaLM 540B scores 79.0 on GSM8K"
(79.0 is the SVAMP figure) was insufficient evidence instead of contradicted, because the claim did not say which of "17.9 56.9" it meant."""
import pytest

from backend.tutor.claim_support import assess

pytestmark = pytest.mark.prereqai

PAIRED = "Table 2 (Table 2: Standard prompting versus chain of thought prompting.) row PaLM 540B: GSM8K (standard / CoT): 17.9 56.9; SVAMP (standard / CoT): 69.4 79.0"
TRIPLE = "Table 9 (Table 9: Accuracy under three prompts.) row Model A: Acc (zero / few / cot): 10.0 20.0 30.0"


def verdict(claim, passage):
    return assess(claim, [passage])[0]["verdict"]


@pytest.mark.parametrize("claim, passage, expected", [
    ("PaLM 540B scores 79.0 on GSM8K.", PAIRED, "contradicted"),
    ("PaLM 540B scores 69.4 on GSM8K.", PAIRED, "contradicted"),
    ("PaLM 540B scores 56.9 on GSM8K.", PAIRED, "supported"),
    ("Model A scores 20.0 on Acc.", TRIPLE, "supported"),
    ("Model A scores 25.0 on Acc.", TRIPLE, "contradicted"),
])
def test_an_unconditioned_figure_is_checked_against_every_value(claim, passage, expected):
    assert verdict(claim, passage) == expected


def test_the_reason_names_the_values_a_wrong_figure_is_measured_against():
    assert "17.9 (standard), 56.9 (cot)" in assess("PaLM 540B scores 79.0 on GSM8K.", [PAIRED])[0]["reason"]


@pytest.mark.parametrize("claim, expected", [
    ("PaLM 540B scores 56.9 on GSM8K with standard prompting.", "contradicted"),
    ("PaLM 540B scores 56.9 on GSM8K with chain-of-thought prompting.", "supported"),
    ("PaLM 62B scores 56.9 on GSM8K.", "insufficient_evidence"),
])
def test_named_conditions_and_other_models_are_unchanged(claim, expected):
    assert verdict(claim, PAIRED) == expected
