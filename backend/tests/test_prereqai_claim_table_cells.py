"""Claims about a table figure are checked against the table-row sentence (audit 27 Dec 2026): "Mixtral 8x7B scores 70.6% on MMLU." against "Table 2 (...) row Mixtral 8x7B: MMLU:
70.6%; ..." was insufficient evidence, and so was the GSM8K figure claimed for MMLU. The named row and column decide; a paired cell needs the claim to name its condition."""
import pytest

from backend.tutor.claim_support import assess

pytestmark = pytest.mark.prereqai

ROW = "Table 2 (Table 2: Comparison of Mixtral with Llama.) row Mixtral 8x7B: MMLU: 70.6%; HellaSwag: 84.4%; GSM8K: 74.4%"
PAIRED = "Table 2 (Table 2: Standard prompting versus chain of thought prompting.) row PaLM 540B: GSM8K (standard / CoT): 17.9 56.9; SVAMP (standard / CoT): 69.4 79.0"


@pytest.mark.parametrize("claim, passage, expected", [
    ("Mixtral 8x7B scores 70.6% on MMLU.", ROW, "supported"),
    ("Mixtral 8x7B reaches 74.4% on GSM8K.", ROW, "supported"),
    ("Mixtral 8x7B achieves 84.4% on HellaSwag.", ROW, "supported"),
    ("Mixtral 8x7B obtains 70.6% on MMLU.", ROW, "supported"),
    ("Mixtral 8x7B scores 74.4% on MMLU.", ROW, "contradicted"),
    ("Mixtral 8x7B scores 68.2% on MMLU.", ROW, "contradicted"),
    ("Llama 2 70B scores 70.6% on MMLU.", ROW, "insufficient_evidence"),
    ("Mixtral 8x7B scores 60.1% on ARC.", ROW, "insufficient_evidence"),
    ("PaLM 540B scores 56.9 on GSM8K with CoT.", PAIRED, "supported"),
    ("PaLM 540B scores 17.9 on GSM8K with standard prompting.", PAIRED, "supported"),
    ("PaLM 540B scores 30.0 on GSM8K with CoT.", PAIRED, "contradicted"),
    ("PaLM 540B scores 17.9 on GSM8K.", PAIRED, "supported"),  # a value of the paired cell, under the condition it has (25 Dec 2026; was insufficient evidence)
])
def test_the_named_row_and_column_decide(claim, passage, expected):
    assert assess(claim, [passage])[0]["verdict"] == expected


def test_a_prose_passage_is_unchanged():
    assert assess("Mixtral 8x7B scores 70.6% on MMLU.", ["Mixtral 8x7B scores 70.6% on MMLU."])[0]["verdict"] == "supported"
