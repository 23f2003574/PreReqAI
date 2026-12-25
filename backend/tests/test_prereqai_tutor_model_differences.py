"""The difference between two named models on a benchmark is calculated (audit 29 Dec 2026): "How many points higher is Mixtral than Mistral 7B on MMLU?" listed 70.6% and 62.5% and said
"Mixtral is higher" without the 8.1 points, and "What is the difference between Mixtral 8x7B and LLaMA 2 70B on MMLU?" returned only Mixtral's figure."""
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
    sessions = {}
    for name in ("mixtral", "chain-of-thought"):
        with open(f"backend/prereqai_eval/benchmark/pdfs/{name}.pdf", "rb") as handle:
            sessions[name] = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]

    def answer(question, paper="mixtral"):
        response = client.post(f"/api/session/{sessions[paper]}/question", json={"question": question}).json()["responses"][0]
        return response["answer"], response.get("citations") or []
    yield answer
    patch.undo()


@pytest.mark.parametrize("question, expected", [
    ("How many points higher is Mixtral than Mistral 7B on MMLU?",
     "Mixtral 8x7B, MMLU: 70.6% (Table 2, page 4); Mistral 7B, MMLU: 62.5% (Table 2, page 4). Mixtral 8x7B is higher by 8.1 percentage points (+8.1)."),
    ("What is the difference between Mixtral 8x7B and LLaMA 2 70B on MMLU?",
     "Mixtral 8x7B, MMLU: 70.6% (Table 2, page 4); LLaMA 2 70B, MMLU: 69.9% (Table 2, page 4). Mixtral 8x7B is higher by 0.7 percentage points (+0.7)."),
    ("How many points lower is Mistral 7B than Mixtral on MMLU?",
     "Mixtral 8x7B, MMLU: 70.6% (Table 2, page 4); Mistral 7B, MMLU: 62.5% (Table 2, page 4). Mixtral 8x7B is higher by 8.1 percentage points (+8.1)."),
    ("What is the gap between Mixtral 8x7B and LLaMA 2 13B on GSM8K?",
     "Mixtral 8x7B, GSM8K: 74.4% (Table 2, page 4); LLaMA 2 13B, GSM8K: 34.3% (Table 2, page 4). Mixtral 8x7B is higher by 40.1 percentage points (+40.1)."),
])
def test_the_difference_names_both_models_both_figures_and_the_gap(ask, question, expected):
    answer, citations = ask(question)
    assert answer == expected
    assert len(citations) == 2


def test_a_comparison_that_asks_for_no_number_is_unchanged(ask):
    assert ask("Which scores higher on MMLU, Mixtral 8x7B or Mistral 7B?")[0].endswith("Mixtral 8x7B is higher.")


def test_a_model_the_tables_lack_gives_no_difference(ask):
    answer, _ = ask("How many points higher is Mixtral than GPT-4 on MMLU?")
    assert answer.startswith("Only Mixtral 8x7B has a MMLU figure") and "+" not in answer


def test_a_benchmark_the_tables_lack_gives_no_difference(ask):
    answer, _ = ask("What is the difference between Mixtral 8x7B and Mistral 7B on MT-Bench?")
    assert "higher by" not in answer


def test_paired_conditions_get_a_difference_per_condition(ask):
    answer, _ = ask("What is the difference between PaLM 540B and PaLM 62B on GSM8K?", "chain-of-thought")
    assert "PaLM 540B is higher by 8.3 points with standard" in answer and "PaLM 540B is higher by 27 points with CoT" in answer


def test_a_change_between_conditions_is_still_a_delta_question(ask):
    answer, _ = ask("How much does chain of thought improve PaLM 540B on GSM8K?", "chain-of-thought")
    assert "from 17.9 (standard) to 56.9 (CoT): +39.0" in answer
