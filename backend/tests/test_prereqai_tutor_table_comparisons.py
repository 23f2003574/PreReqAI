"""Comparison and loosely worded figure questions are answered from the paper's tables (audit 27 Dec 2026): "Which model scores higher on MMLU, Mixtral 8x7B or LLaMA 2 70B?",
"How does Mixtral 8x7B do on GSM8K?" and "What does Mixtral score on MMLU?" got quotations or a wrong cell. A family name that begins exactly one row label names that row; one that
begins several is asked back rather than guessed."""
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
    yield lambda question: client.post(f"/api/session/{session}/question", json={"question": question}).json()["responses"][0]
    patch.undo()


def test_a_comparison_gives_both_figures_and_the_higher_one(ask):
    response = ask("Which model scores higher on MMLU, Mixtral 8x7B or LLaMA 2 70B?")
    answer = response["answer"]
    assert "70.6%" in answer and "69.9%" in answer and answer.endswith("Mixtral 8x7B is higher.") and len(response["citations"]) >= 1


@pytest.mark.parametrize("question, start", [("How does Mixtral 8x7B do on GSM8K?", "74.4%: Table 2 (page 4), row Mixtral 8x7B, column GSM8K."),
                                             ("What does Mixtral score on MMLU?", "70.6%: Table 2 (page 4), row Mixtral 8x7B, column MMLU.")])
def test_loose_wording_and_a_unique_family_name_get_the_cell(ask, question, start):
    assert ask(question)["answer"].startswith(start)


def test_a_family_name_of_several_rows_is_asked_back(ask):
    answer = ask("What does LLaMA 2 score on MMLU?")["answer"]
    assert answer.startswith("The paper's tables have several rows that match:") and "LLaMA 2 70B" in answer and "LLaMA 2 7B" in answer and "%" not in answer


def test_no_figure_is_invented_and_definitions_stay(ask):
    assert "%:" not in ask("What does Mixtral score on SQuAD?")["answer"][:12]
    assert ", row " not in ask("What is GSM8K?")["answer"]
