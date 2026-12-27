"""A table row whose caption holds several sentences, one of them a comparison, is still a row (audit 29 Dec 2026): the real Mixtral Table 2 caption ("... Mixtral outperforms or
matches Llama 2 70B performance on almost all popular benchmarks ...") cut the row passage in two, so "LLaMA 2 70B scores 69.9 on MMLU" was insufficient evidence instead of supported."""
import pytest

from backend.tutor.claim_support import assess

pytestmark = pytest.mark.prereqai

MIXTRAL = ("Table 2 (Table 2: Comparison of Mixtral with Llama. Mixtral outperforms or matches Llama 2 70B performance on almost all popular benchmarks while usi) "
           "row LLaMA 2 70B: column 1: 70B; MMLU: 69.9%; HellaS: 85.4%; GSM8K: 69.6%")
PALM = ("Table 2 (Table 2: Standard prompting versus chain of thought prompting. Chain of thought prompting outperforms standard prompting on all five benchmarks.) "
        "row PaLM 540B: GSM8K (standard / CoT): 17.9 56.9; SVAMP (standard / CoT): 69.4 79.0")
SHORT = "Table 2 (Table 2: Comparison of Mixtral with Llama.) row LLaMA 2 70B: column 1: 70B; MMLU: 69.9%; GSM8K: 69.6%"


def verdict(claim, passage):
    return assess(claim, [passage])[0]["verdict"]


@pytest.mark.parametrize("claim, passage, expected", [
    ("LLaMA 2 70B scores 69.9 on MMLU.", MIXTRAL, "supported"),
    ("LLaMA 2 70B scores 69.6 on GSM8K.", MIXTRAL, "supported"),
    ("LLaMA 2 70B scores 50 on MMLU.", MIXTRAL, "contradicted"),
    ("LLaMA 2 70B scores 69.9 on HellaS.", MIXTRAL, "contradicted"),
    ("PaLM 540B scores 56.9 on GSM8K with chain of thought.", PALM, "supported"),
    ("PaLM 540B scores 10.0 on GSM8K with chain of thought.", PALM, "contradicted"),
    ("LLaMA 2 70B scores 69.9 on MMLU.", SHORT, "supported"),
    ("LLaMA 2 70B scores 50 on MMLU.", SHORT, "contradicted"),
])
def test_a_cell_claim_is_checked_against_its_row_whatever_the_caption_says(claim, passage, expected):
    assert verdict(claim, passage) == expected


def test_a_claim_about_the_caption_is_still_checked_against_it():
    assert verdict("Chain of thought prompting outperforms standard prompting on all five benchmarks.", PALM) == "supported"
    assert verdict("Chain of thought prompting underperforms standard prompting on all five benchmarks.", PALM) != "supported"


def test_the_caption_comparison_is_not_evidence_for_a_cell():
    # the caption says Mixtral outperforms Llama 2 70B; that says nothing about the 69.9 cell
    assert verdict("Mixtral scores 69.9 on MMLU.", MIXTRAL) != "supported"
