"""A claimed change between the paired conditions of a table cell is checked against both cells (audit 28 Dec 2026): "PaLM 540B improves from 17.9 to 56.9 on GSM8K with CoT"
and "Chain-of-thought prompting hurts PaLM 540B on GSM8K" were insufficient evidence against "GSM8K (standard / CoT): 17.9 56.9"."""
import pytest

from backend.tutor.claim_support import assess

pytestmark = pytest.mark.prereqai

PAIRED = "Table 2 (Table 2: Standard prompting versus chain of thought prompting.) row PaLM 540B: GSM8K (standard / CoT): 17.9 56.9; SVAMP (standard / CoT): 69.4 79.0"
SINGLE = "Table 2 (Table 2: Comparison of Mixtral with Llama.) row Mixtral 8x7B: MMLU: 70.6%; GSM8K: 74.4%"


@pytest.mark.parametrize("claim, expected", [
    ("PaLM 540B improves from 17.9 to 56.9 on GSM8K with CoT.", "supported"),
    ("PaLM 540B improves from 17.9 to 56.9 on GSM8K with chain-of-thought prompting.", "supported"),
    ("Chain-of-thought prompting improves PaLM 540B on GSM8K.", "supported"),
    ("Chain-of-thought prompting improves PaLM 540B on GSM8K by 39 points.", "supported"),
    ("Chain-of-thought prompting hurts PaLM 540B on GSM8K.", "contradicted"),
    ("Chain-of-thought prompting improves PaLM 540B on GSM8K by 20 points.", "contradicted"),
    ("PaLM 540B improves from 17.9 to 60.0 on GSM8K with CoT.", "contradicted"),
    ("PaLM 540B drops from 17.9 to 56.9 on GSM8K.", "contradicted"),
    ("PaLM 540B improves from 69.4 to 79.0 on GSM8K.", "contradicted"),  # the SVAMP figures
])
def test_a_change_between_the_conditions_of_a_cell(claim, expected):
    assert assess(claim, [PAIRED])[0]["verdict"] == expected


@pytest.mark.parametrize("claim, passage", [
    ("Chain-of-thought prompting improves Mixtral 8x7B on MMLU.", SINGLE),  # one value per cell: no change to read
    ("Chain-of-thought prompting improves PaLM 62B on GSM8K.", PAIRED),  # another model
    ("Chain-of-thought prompting improves PaLM 540B on HellaSwag.", PAIRED),  # another benchmark
])
def test_no_change_is_inferred_from_other_rows_columns_or_single_values(claim, passage):
    assert assess(claim, [passage])[0]["verdict"] == "insufficient_evidence"
