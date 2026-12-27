"""Also: "Which model benefits most from chain of thought?" named no benchmark and got a concept definition; it now asks which benchmark. A setting is not a model (audit 26 Dec 2026): "What does GPT-3 score on GSM8K with standard prompting?" was answered from Table 6's ablation row "Standard prompting" (6.5 and a
spread of 0.4), because the question names that label whole, while GPT-3 175B's own rows ("(standard)", "(chain of thought)") were thought ambiguous."""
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
    yield lambda question: client.post(f"/api/session/{session}/question", json={"question": question}).json()["responses"][0]["answer"]
    patch.undo()


@pytest.mark.parametrize("question", ["What does GPT-3 score on GSM8K with standard prompting?", "What does GPT-3 175B score on GSM8K with standard prompting?"])
def test_a_models_standard_figure_comes_from_its_own_row(ask, question):
    answer = ask(question)
    assert answer.startswith("15.6:") and "GPT-3 175B (standard)" in answer and "Table 6" not in answer.split("The row reads")[0]


def test_the_chain_of_thought_figure_of_the_same_model_is_unchanged(ask):
    assert ask("What does GPT-3 score on GSM8K with chain of thought?").startswith("46.9:")


def test_a_question_that_names_only_a_setting_still_reads_the_setting_row(ask):
    assert "Standard prompting" in ask("What does standard prompting score on GSM8K in the ablation table?").split("The row reads")[0]


def test_benefits_most_without_a_benchmark_asks_which_one(ask):
    answer = ask("Which model benefits most from chain of thought?")
    assert answer.startswith("The answer differs by benchmark, so name one:") and "GSM8K" in answer and "Coin Flip" not in answer
    assert ask("Which model benefits most from chain of thought on GSM8K?").startswith("Codex benefits most")
