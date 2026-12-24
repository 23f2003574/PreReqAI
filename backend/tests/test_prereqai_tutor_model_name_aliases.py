"""A versioned model name is not a concept alias (audit 27 Dec 2026): the registry lists "GPT" and "BERT" as aliases of Large Language Model, so "Is Mixtral better than GPT-3.5
on MMLU?" opened with the definition of a large language model. A model named with its version or size is that model; asking what GPT or an LLM is still gets the definition."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app

pytestmark = pytest.mark.prereqai
LLM = "Large Language Model:"


@pytest.fixture(scope="module")
def ask(tmp_path_factory):
    patch = pytest.MonkeyPatch()
    patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
    patch.delenv("PREREQAI_PROFILE_DIR", raising=False)
    client = TestClient(app, base_url="http://localhost")
    with open("backend/prereqai_eval/benchmark/pdfs/mixtral.pdf", "rb") as handle:
        session = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]
    yield lambda question: client.post(f"/api/session/{session}/question", json={"question": question}).json()["responses"][0]["answer"]
    patch.undo()


@pytest.mark.parametrize("question", ["Is Mixtral better than GPT-3.5 on MMLU?", "How does Mixtral compare with GPT-4?", "Is BERT-base smaller than Mixtral?"])
def test_a_versioned_model_name_gets_no_llm_definition(ask, question):
    assert LLM not in ask(question)


@pytest.mark.parametrize("question", ["What is GPT?", "What is an LLM?"])
def test_asking_what_the_family_or_concept_is_keeps_the_definition(ask, question):
    assert ask(question).startswith(LLM)
