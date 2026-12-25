"""Approximate and bounded figures are checked against the table cell (audit 28 Dec 2026): "about 71%", "over 70%" and "under 70%" against Mixtral's "MMLU: 70.6%" were all
insufficient evidence, although prose already read "over" and "under". A bound on a column the row lacks stays insufficient."""
import pytest

from backend.tutor.claim_support import assess

pytestmark = pytest.mark.prereqai

ROW = "Table 2 (Table 2: Comparison of Mixtral with Llama.) row Mixtral 8x7B: MMLU: 70.6%; GSM8K: 74.4%"
PAIRED = "Table 2 (Table 2: Standard prompting versus chain of thought prompting.) row PaLM 540B: GSM8K (standard / CoT): 17.9 56.9"


@pytest.mark.parametrize("claim, passage, expected", [
    ("Mixtral 8x7B scores about 71% on MMLU.", ROW, "supported"),
    ("Mixtral 8x7B scores over 70% on MMLU.", ROW, "supported"),
    ("Mixtral 8x7B scores at least 70.6% on MMLU.", ROW, "supported"),
    ("Mixtral 8x7B scores under 70% on MMLU.", ROW, "contradicted"),
    ("Mixtral 8x7B scores about 75% on MMLU.", ROW, "contradicted"),
    ("PaLM 540B scores over 50 on GSM8K with CoT.", PAIRED, "supported"),
    ("PaLM 540B scores over 10 on GSM8K.", PAIRED, "supported"),
    ("PaLM 540B scores under 10 on GSM8K.", PAIRED, "contradicted"),
])
def test_bounds_and_approximations_against_a_cell(claim, passage, expected):
    assert assess(claim, [passage])[0]["verdict"] == expected


@pytest.mark.parametrize("claim, passage", [
    ("Mixtral 8x7B scores over 70% on HellaSwag.", ROW),  # the row has no HellaSwag column
    ("PaLM 540B scores over 50 on GSM8K.", PAIRED),  # true of one condition only, and the claim names none
    ("LLaMA 2 70B scores over 50% on MMLU.", ROW),  # no row for that model
])
def test_a_bound_the_table_cannot_settle_stays_insufficient(claim, passage):
    assert assess(claim, [passage])[0]["verdict"] == "insufficient_evidence"
