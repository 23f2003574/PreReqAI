"""A table-figure claim is also checked against a table given the other way round, a benchmark per row and a model per column (audit 28 Dec 2026): "GPT-3.5 scores 70.0% on MMLU."
against Mixtral's Table 3 row "MMLU (MCQ in 57 subjects): LLaMA 2 70B: 69.9%; GPT-3.5: 70.0%; Mixtral 8x7B: 70.6%" was insufficient evidence, and so was a wrong figure."""
import pytest

from backend.tutor.claim_support import assess

pytestmark = pytest.mark.prereqai

TURNED = "Table 3 (Table 3: Comparison of Mixtral with Llama 2 70B and GPT-3.5.) row MMLU (MCQ in 57 subjects): LLaMA 2 70B: 69.9%; GPT-3.5: 70.0%; Mixtral 8x7B: 70.6%"


@pytest.mark.parametrize("claim, expected", [
    ("GPT-3.5 scores 70.0% on MMLU.", "supported"),
    ("GPT-3.5 scores 85.0% on MMLU.", "contradicted"),
    ("Mixtral 8x7B scores 70.6% on MMLU.", "supported"),
    ("Mixtral 8x7B scores 69.9% on MMLU.", "contradicted"),
    ("GPT-4 scores 70.0% on MMLU.", "insufficient_evidence"),
    ("GPT-3.5 scores 70.0% on HellaSwag.", "insufficient_evidence"),
])
def test_the_model_column_of_the_benchmark_row_decides(claim, expected):
    assert assess(claim, [TURNED])[0]["verdict"] == expected


def test_a_benchmark_row_without_a_model_column_is_no_evidence():
    assert assess("GPT-3.5 scores 70.0% on MMLU.", ["Table 5 (Table 5: Results.) row MMLU: Accuracy: 70.0%; Error: 30.0%"])[0]["verdict"] == "insufficient_evidence"
