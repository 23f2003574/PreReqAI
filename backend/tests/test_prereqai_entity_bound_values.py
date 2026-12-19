"""A value asked of a named model is answered from sentences about that model (19 Dec audit task 9): "How many experts does GPT-4 use?" and "What is the window size of GPT-3.5?" of the Mixtral
paper, and "What learning rate was used to train GPT-4?" of the DPO paper, abstain or quote sentences that name the model; Mixtral's 47B figure is not an answer about Llama 2 70B; near-names are
not substituted ("GPT-3.5" is not "GPT-3", "Llama 2 7B" is not "Llama 2 70B"); questions about the paper's own model are answered as before."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.platform import platform
from backend.tutor import grounding

pytestmark = pytest.mark.prereqai
client = TestClient(app, base_url="http://localhost")
PDFS = {name: f"backend/prereqai_eval/benchmark/pdfs/{name}.pdf" for name in ("mixtral", "dpo")}
ABSTAIN = "I could not find a passage in this paper that answers that question"


@pytest.fixture(scope="module")
def sessions(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
        yield {name: platform.analyze(path)["session_id"] for name, path in PDFS.items()}


def ask(sessions, paper, question):
    response = client.post(f"/api/session/{sessions[paper]}/question", json={"question": question})
    assert response.status_code == 200, response.text
    return response.json()["responses"][0]["answer"]


@pytest.mark.parametrize("paper, question", [
    ("mixtral", "How many experts does GPT-4 use?"),
    ("mixtral", "What is the window size of GPT-3.5?"),
    ("dpo", "What learning rate was used to train GPT-4?"),
])
def test_a_figure_asked_of_a_model_the_paper_does_not_describe_abstains_or_quotes_that_model(sessions, paper, question):
    answer = ask(sessions, paper, question)
    assert "Large Language Model:" not in answer  # not the concept's generic definition
    assert ABSTAIN in answer or all(entity in quote for quote in answer.split("“")[1:] for entity in ("GPT-4", "GPT-3.5") if entity in question)


def test_the_47b_figure_of_mixtral_is_not_an_answer_about_llama_2(sessions):
    answer = ask(sessions, "mixtral", "How many parameters does Llama 2 70B have?")
    assert "47B" not in answer and "Llama 2 70B" in answer


def test_the_dpo_learning_rate_is_not_an_answer_about_gpt_4(sessions):
    assert "1e-6" not in ask(sessions, "dpo", "What learning rate was used to train GPT-4?")


@pytest.mark.parametrize("paper, question, fragment", [
    ("mixtral", "What is the context size of Mixtral?", "32k"),
    ("mixtral", "How many parameters does Mixtral have?", "47B"),
    ("dpo", "What is the learning rate used in DPO?", "1e-6"),
])
def test_questions_about_the_papers_own_subject_are_answered_as_before(sessions, paper, question, fragment):
    assert fragment in ask(sessions, paper, question)


def test_entities_are_found_exactly_and_never_matched_by_a_near_name():
    assert grounding.named_entities("How many parameters does Llama 2 70B have?") == [["llama", "2", "70b"]]
    assert grounding.named_entities("Is GPT-4 better than GPT-3.5?") == [["gpt", "4"], ["gpt", "3.5"]]
    assert grounding.named_entities("What is the capital of France?") == [] and grounding.named_entities("What is the optimizer?") == []
    assert grounding._mentions("it outperforms GPT-3.5 on all", ["gpt", "3.5"]) and not grounding._mentions("it outperforms GPT-3 on all", ["gpt", "3.5"])
    assert not grounding._mentions("Llama 2 7B has 7B parameters", ["llama", "2", "70b"]) and not grounding._mentions("GPT-4 and GPT-3.5", ["gpt", "4", "gpt"])


def test_only_a_request_for_a_figure_binds_the_answer_to_the_entity():
    assert grounding.binds_entities("How many experts does GPT-4 use?") and grounding.binds_entities("What is the window size of GPT-3.5?")
    assert not grounding.binds_entities("Who made GPT-4?") and not grounding.binds_entities("How many experts are there?")
