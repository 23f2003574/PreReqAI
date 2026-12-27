"""Models that sit in different tables are compared from the table that holds them (audit 29 Dec 2026): "Is Mixtral better than GPT-3.5 on MMLU?" answered that no table gives GPT-3.5, although
Table 3 gives both (70.6 and 70.0): its model columns were matched only by their full name ("Mixtral 8x7B"), never by the family the question named."""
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
    with open("backend/prereqai_eval/benchmark/pdfs/mixtral.pdf", "rb") as handle:
        session = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]

    def answer(question):
        response = client.post(f"/api/session/{session}/question", json={"question": question}).json()["responses"][0]
        return response["answer"], response.get("citations") or []
    yield answer
    patch.undo()


def test_mixtral_against_gpt_35_is_compared_in_table_3(ask):
    answer, citations = ask("Is Mixtral better than GPT-3.5 on MMLU?")
    assert answer == "Yes. MMLU, Mixtral 8x7B: 70.6% (Table 3, page 5); MMLU, GPT-3.5: 70.0% (Table 3, page 5). Mixtral 8x7B is higher."
    assert len(citations) == 2


def test_the_direction_and_the_gap_follow_the_question(ask):
    assert ask("Does GPT-3.5 beat Mixtral on MMLU?")[0].startswith("No. MMLU, Mixtral 8x7B: 70.6%")
    assert ask("How many points higher is Mixtral than GPT-3.5 on MMLU?")[0].endswith("Mixtral 8x7B is higher by 0.6 percentage points (+0.6).")
    assert ask("Is GPT-3.5 better than LLaMA 2 70B on MMLU?")[0].startswith("Yes. MMLU, LLaMA 2 70B: 69.9% (Table 3, page 5); MMLU, GPT-3.5: 70.0%")


def test_other_benchmarks_of_the_same_table_work(ask):
    assert ask("Is Mixtral better than GPT-3.5 on GSM8K?")[0].startswith("Yes. GSM-8K, Mixtral 8x7B: 58.4% (Table 3, page 5); GSM-8K, GPT-3.5: 57.1%")
    assert ask("Is Mixtral better than GPT-3.5 on HellaSwag?")[0].startswith("Yes. HellaSwag, Mixtral 8x7B: 86.7% (Table 3, page 5); HellaSwag, GPT-3.5: 85.5%")


def test_a_model_the_paper_lacks_is_refused(ask):
    answer, _ = ask("Is Mixtral better than GPT-4 on MMLU?")
    assert answer.startswith("Only Mixtral 8x7B has a MMLU figure") and not answer.startswith(("Yes", "No"))


def test_a_different_size_is_not_the_column_of_another(ask):
    answer, _ = ask("Is LLaMA 1 33B better than GPT-3.5 on MMLU?")
    assert "LLaMA 2 70B" not in answer and "56.8%" in answer


def test_models_in_different_tables_are_not_compared_across_them(ask):
    answer, citations = ask("Is Mistral 7B better than GPT-3.5 on MMLU?")
    assert "No single table gives all the models you named" in answer and not answer.startswith(("Yes", "No"))
    assert "Table 2 (page 4), row Mistral 7B, column MMLU: 62.5%" in answer and "Table 3 (page 5), row MMLU, column GPT-3.5: 70.0%" in answer
    assert len(citations) == 2


def test_models_of_the_same_table_are_unchanged(ask):
    assert ask("Is Mixtral higher than Mistral 7B on MMLU?")[0].startswith("Yes. Mixtral 8x7B, MMLU: 70.6% (Table 2, page 4)")
