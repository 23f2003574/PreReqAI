"""Claims about the prompting-condition rows of a table (audit 29 Dec 2026): Table 1 of the chain-of-thought paper has one row per model and condition ("row Codex (chain of thought):
GSM8K: 63.1"), and "Codex scores 63.1 on GSM8K with chain of thought" was insufficient evidence against it. The rows of one model are now one row whose cells hold a value per condition."""
import pytest

from backend.tutor.claim_support import assess

pytestmark = pytest.mark.prereqai

CAPTION = "Table 1 (Table 1: Chain of thought prompting outperforms standard prompting for various large language models on ﬁve arithmetic reasoning benchmarks.) "
TABLE = [CAPTION + row for row in (
    "row GPT-3 175B (standard): GSM8K: 15.6; SVAMP: 65.7",
    "row GPT-3 175B (chain of thought): GSM8K: 46.9; SVAMP: 68.9",
    "row GPT-3 175B (+ ext. calc): GSM8K: 49.6; SVAMP: 70.3",
    "row Codex (standard): GSM8K: 19.7; SVAMP: 69.9",
    "row Codex (chain of thought): GSM8K: 63.1; SVAMP: 76.4",
    "row Codex (+ ext. calc): GSM8K: 65.4; SVAMP: 77.0",
)]
MCQ = ["Table 3 (Table 3: Comparison.) row HellaSwag (10-shot): LLaMA 2 70B: 87.1%; Mixtral 8x7B: 86.7%"]


def verdict(claim, passages=TABLE):
    return assess(claim, passages)[0]["verdict"]


@pytest.mark.parametrize("claim, expected", [
    ("Codex scores 63.1 on GSM8K with chain of thought.", "supported"),
    ("Codex scores 19.7 on GSM8K with chain of thought.", "contradicted"),
    ("Codex scores 19.7 on GSM8K with standard prompting.", "supported"),
    ("Codex scores 63.1 on GSM8K with standard prompting.", "contradicted"),
    ("GPT-3 175B scores 46.9 on GSM8K with chain of thought.", "supported"),
    ("GPT-3 175B scores 49.6 on GSM8K with an external calculator.", "supported"),
    ("GPT-3 175B scores 46.9 on GSM8K with an external calculator.", "contradicted"),
    ("Codex scores 63.1 on SVAMP with chain of thought.", "contradicted"),
])
def test_a_claim_is_checked_against_the_row_of_its_condition(claim, expected):
    assert verdict(claim) == expected


def test_a_claim_naming_no_condition_is_checked_against_every_value_of_the_model():
    assert verdict("Codex scores 19.7 on GSM8K.") == "supported"
    assert verdict("Codex scores 99 on GSM8K.") == "contradicted"


def test_a_model_without_a_row_is_still_insufficient():
    assert verdict("Codex scores 63.1 on GSM8K with chain of thought.", TABLE[:3]) == "insufficient_evidence"
    assert verdict("PaLM 540B scores 56.9 on GSM8K with chain of thought.") == "insufficient_evidence"


def test_the_condition_rows_give_the_change_between_conditions():
    assert verdict("Chain of thought improves Codex on GSM8K by 43.4 points.") == "supported"
    assert verdict("Chain of thought improves Codex on GSM8K by 10 points.") == "contradicted"


def test_a_parenthesised_label_that_is_not_a_condition_is_left_alone():
    assert verdict("Mixtral 8x7B scores 86.7 on HellaSwag.", MCQ) == "supported"
    assert verdict("Mixtral 8x7B scores 80 on HellaSwag.", MCQ) == "contradicted"
