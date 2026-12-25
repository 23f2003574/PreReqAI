"""The prompting condition a question names narrows an ambiguous model family (audit 29 Dec 2026): "What does GPT-3 score on GSM8K with chain of thought?" answered "several rows match: GPT-3
175B (+ ext. calc), (chain of thought), (standard)", although the question names the condition and only one of those rows has it."""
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


@pytest.mark.parametrize("question, start", [
    ("What does GPT-3 score on GSM8K with chain of thought?", "46.9: Table 1 (page 20), row GPT-3 175B (chain of thought), column GSM8K"),
    ("What does GPT-3 score on SVAMP with CoT?", "68.9: Table 1 (page 20), row GPT-3 175B (chain of thought), column SVAMP"),
    ("What does GPT-3 score on GSM8K with an external calculator?", "49.6: Table 1 (page 20), row GPT-3 175B (+ ext. calc), column GSM8K"),
])
def test_the_named_condition_picks_the_one_row_that_has_it(ask, question, start):
    answer, citations = ask(question)
    assert answer.startswith(start)
    assert len(citations) == 1


def test_a_family_with_several_models_lists_only_the_rows_of_that_condition(ask):
    answer, _ = ask("What does PaLM score on GSM8K with chain of thought?")
    assert answer.startswith("The paper's tables have several rows that match:")
    assert "PaLM 540B (chain of thought)" in answer and "PaLM 62B" in answer
    assert "(standard)" not in answer and "(+ ext. calc)" not in answer


def test_the_external_calculator_list_leaves_out_the_other_conditions(ask):
    answer, _ = ask("What does PaLM score on GSM8K with an external calculator?")
    assert "PaLM 540B (+ ext. calc)" in answer and "(standard)" not in answer and "(chain of thought)" not in answer


def test_no_named_condition_still_asks_which_row(ask):
    answer, citations = ask("What does GPT-3 score on GSM8K?")
    assert answer == "The paper's tables have several rows that match: GPT-3 175B (+ ext. calc), GPT-3 175B (chain of thought), GPT-3 175B (standard). Which one do you mean?"
    assert not citations


def test_a_model_with_the_size_named_is_unchanged(ask):
    assert ask("What does GPT-3 175B score on GSM8K with chain of thought?")[0].startswith("46.9: Table 1 (page 20), row GPT-3 175B (chain of thought)")
    assert ask("What does Codex score on GSM8K with chain of thought?")[0].startswith("63.1: Table 1 (page 20), row Codex (chain of thought)")
