"""Table-figure claims in other word orders and with a condition spelled out are checked against the table row (audit 28 Dec 2026): "Mixtral 8x7B's MMLU score is 74.4%." and "On MMLU,
Mixtral 8x7B scores 74.4%." (the GSM8K figure) got no verdict, and "with chain-of-thought prompting" did not name the CoT sub-column."""
import pytest

from backend.tutor.claim_support import _table_cell_verdict, assess

pytestmark = pytest.mark.prereqai

ROW = "Table 2 (Table 2: Comparison of Mixtral with Llama.) row Mixtral 8x7B: MMLU: 70.6%; GSM8K: 74.4%"
PAIRED = "Table 2 (Table 2: Standard prompting versus chain of thought prompting.) row PaLM 540B: GSM8K (standard / CoT): 17.9 56.9; SVAMP (standard / CoT): 69.4 79.0"


@pytest.mark.parametrize("claim, passage, expected", [
    ("Mixtral 8x7B has a score of 70.6% on MMLU.", ROW, "supported"),
    ("Mixtral 8x7B's MMLU score is 70.6%.", ROW, "supported"),
    ("On MMLU, Mixtral 8x7B scores 70.6%.", ROW, "supported"),
    ("Mixtral 8x7B's MMLU score is 74.4%.", ROW, "contradicted"),
    ("On MMLU, Mixtral 8x7B scores 74.4%.", ROW, "contradicted"),
    ("Mixtral 8x7B has a score of 74.4% on MMLU.", ROW, "contradicted"),
    ("PaLM 540B scores 56.9 on GSM8K with chain-of-thought prompting.", PAIRED, "supported"),
    ("PaLM 540B scores 17.9 on GSM8K with standard prompting.", PAIRED, "supported"),
    ("PaLM 540B scores 56.9 on GSM8K with standard prompting.", PAIRED, "contradicted"),
])
def test_each_wording_is_checked_against_the_cell(claim, passage, expected):
    assert assess(claim, [passage])[0]["verdict"] == expected


def test_other_numbers_are_not_table_claims():
    assert _table_cell_verdict("Mixtral has 70.6% of parameters.", [ROW]) is None
    assert assess("Mixtral 8x7B scores 70.6% on MMLU.", ["Mixtral 8x7B scores 70.6% on MMLU."])[0]["verdict"] == "supported"
