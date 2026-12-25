"""A model is ranked under a condition in the table that reports it (audit 29 Dec 2026): "Which model is best on GSM8K with an external calculator?" answered "Table 2 gives no GSM8K figure
under + ext. calc", because only the table with the most models (Table 2) was looked at; the external-calculator rows are in Table 1."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app

pytestmark = pytest.mark.prereqai


@pytest.fixture(scope="module")
def ask(tmp_path_factory):
    patch = pytest.MonkeyPatch()
    patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
    patch.delenv("PREREQAI_PROFILE_DIR", raising=False)
    client = TestClient(app, base_url="http://localhost")
    with open("backend/prereqai_eval/benchmark/pdfs/chain-of-thought.pdf", "rb") as handle:
        session = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]

    def answer(question):
        response = client.post(f"/api/session/{session}/question", json={"question": question}).json()["responses"][0]
        return response["answer"], response.get("citations") or []
    yield answer
    patch.undo()


@pytest.mark.parametrize("question, expected", [
    ("Which model is best on GSM8K with an external calculator?", "Codex is highest on GSM8K with + ext. calc in Table 1 (page 20), at 65.4, among the 5 models it lists."),
    ("Which model is worst on GSM8K with an external calculator?", "UL2 20B is lowest on GSM8K with + ext. calc in Table 1 (page 20), at 6.9, among the 5 models it lists."),
    ("Which model is best on SVAMP with an external calculator?", "PaLM 540B is highest on SVAMP with + ext. calc in Table 1 (page 20), at 79.8, among the 5 models it lists."),
])
def test_the_condition_is_ranked_in_the_table_that_reports_it(ask, question, expected):
    answer, citations = ask(question)
    assert answer == expected
    assert len(citations) == 1


def test_the_calculator_figures_are_not_ranked_against_the_other_conditions(ask):
    answer, _ = ask("Which model is best on GSM8K with an external calculator?")
    assert "CoT" not in answer and "standard" not in answer and "63.1" not in answer


def test_the_largest_gain_from_the_calculator_is_unchanged(ask):
    assert ask("Which model benefits most from an external calculator on GSM8K?")[0].startswith("Codex benefits most from + ext. calc on GSM8K in Table 1 (page 20): Codex from 19.7 to 65.4 (+45.7)")


def test_single_table_rankings_are_unchanged(ask):
    assert ask("Which model is best on GSM8K with chain of thought?")[0] == "Codex is highest on GSM8K with CoT in Table 2 (page 21), at 63.1, among the 14 models it lists."
    assert ask("Which model is best on GSM8K with standard prompting?")[0] == "Codex is highest on GSM8K with standard in Table 2 (page 21), at 19.7, among the 14 models it lists."


def test_a_condition_no_table_reports_for_the_benchmark_is_said(ask):
    answer, citations = ask("Which model is best on SingleOp with an external calculator?")
    assert answer == "Table 3 gives no SingleOp figure under + ext. calc, so I cannot say which model is best there."
    assert not citations
