"""Two prompting conditions of one figure are compared directly (audit 29 Dec 2026): "Is chain of thought better than standard for PaLM 540B on GSM8K?" said that only one model has a figure
and that it could not compare them, although Table 2 gives 17.9 (standard) and 56.9 (CoT) in one cell."""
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

    def answer(question, paper="chain-of-thought"):
        response = client.post(f"/api/session/{sessions[paper]}/question", json={"question": question}).json()["responses"][0]
        return response["answer"], response.get("citations") or []
    yield answer
    patch.undo()


@pytest.mark.parametrize("question, expected", [
    ("Is chain of thought better than standard prompting for PaLM 540B on GSM8K?",
     "Yes. CoT 56.9 versus standard 17.9 for PaLM 540B's GSM8K (Table 2, page 21): CoT is higher by 39.0 (+39.0)."),
    ("Is standard prompting better than chain of thought for PaLM 540B on GSM8K?",
     "No. standard 17.9 versus CoT 56.9 for PaLM 540B's GSM8K (Table 2, page 21): CoT is higher by 39.0 (+39.0)."),
    ("Which is higher for GPT-3 175B on GSM8K, standard or chain of thought?",
     "standard 15.6 versus CoT 46.9 for GPT 175B's GSM8K (Table 2, page 21): CoT is higher by 31.3 (+31.3)."),
    ("Is chain of thought better than standard for Codex on SVAMP?",
     "Yes. CoT 76.4 versus standard 69.9 for Codex's SVAMP (Table 2, page 21): CoT is higher by 6.5 (+6.5)."),
    ("Is chain of thought better than standard for GPT 6.7B on SVAMP?",
     "No. CoT 3.1 versus standard 6.1 for GPT 6.7B's SVAMP (Table 2, page 21): standard is higher by 3.0 (+3.0)."),
])
def test_two_conditions_are_compared_with_both_figures_and_the_gap(ask, question, expected):
    answer, citations = ask(question)
    assert answer == expected
    assert len(citations) == 1


def test_the_external_calculator_is_a_condition_too_and_its_rows_are_cited(ask):
    answer, citations = ask("Is chain of thought higher than an external calculator for PaLM 540B on GSM8K?")
    assert answer.startswith("No. CoT 56.9 versus + ext. calc 58.6 for PaLM 540B's GSM8K (Table 1, page 20)") and "+ ext. calc is higher by 1.7" in answer
    assert len(citations) == 2


def test_a_model_with_one_condition_only_cannot_be_compared(ask):
    answer, citations = ask("Is chain of thought better than standard for Mixtral 8x7B on MMLU?", "mixtral")
    assert "cannot compare the two conditions" in answer and "Yes" not in answer and not citations


def test_conditions_of_different_models_are_never_mixed(ask):
    answer, _ = ask("Is chain of thought better than standard for PaLM 540B on SVAMP?")
    assert "PaLM 540B's SVAMP" in answer and "69.4" in answer and "79.0" in answer and "Codex" not in answer


def test_the_change_and_the_plain_lookup_are_unchanged(ask):
    assert "from 17.9 (standard) to 56.9 (CoT): +39.0" in ask("How much does chain of thought improve PaLM 540B on GSM8K?")[0]
    assert ask("What does PaLM 540B score on GSM8K?")[0].startswith("17.9 (standard) and 56.9 (CoT): Table 2")
