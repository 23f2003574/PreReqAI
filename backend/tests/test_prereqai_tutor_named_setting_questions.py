"""'What is the beta of DPO?' is a question about a value in the paper, not a definition request: it is answered with the paper's own passages, or abstains, and never returns the built-in definition of the named method or the 'not in the concept registry' message."""
import os

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.platform import platform
from backend.session import session_manager

pytestmark = pytest.mark.prereqai


def _session(tmp_path_factory, name):
    folder = tmp_path_factory.mktemp("sessions")
    old = os.environ.get("PREREQAI_SESSION_DIR")
    os.environ["PREREQAI_SESSION_DIR"] = str(folder)
    session_manager.sessions.clear()
    try:
        yield platform.analyze(f"backend/prereqai_eval/benchmark/pdfs/{name}.pdf")["session_id"]
    finally:
        session_manager.sessions.clear()
        if old is None:
            os.environ.pop("PREREQAI_SESSION_DIR", None)
        else:
            os.environ["PREREQAI_SESSION_DIR"] = old


@pytest.fixture(scope="module")
def mixtral(tmp_path_factory):
    yield from _session(tmp_path_factory, "mixtral")


def ask(session, question):
    return TestClient(app, base_url="http://localhost").post(f"/api/session/{session}/question", json={"question": question}).json()["responses"][0]


def test_the_beta_of_the_papers_method_is_answered_from_the_paper(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path))
    session_manager.sessions.clear()
    try:
        session = platform.analyze("backend/prereqai_eval/benchmark/pdfs/dpo.pdf")["session_id"]
        answer = ask(session, "What is the beta of DPO?")
    finally:
        session_manager.sessions.clear()
    assert answer["citations"] and ("beta" in answer["answer"].lower() or "\u03b2" in answer["answer"])


def test_a_setting_of_a_method_the_paper_does_not_report_abstains(mixtral):
    answer = ask(mixtral, "What is the batch size for DPO?")
    assert "could not find a passage" in answer["answer"].lower()
    assert not answer["citations"]


@pytest.mark.parametrize("question", ["What is the learning rate of Mixtral?", "What is the hidden size of Mixtral?", "What is the context length of Llama 2?"])
def test_a_setting_of_a_named_model_never_claims_the_concept_registry_is_missing_it(mixtral, question):
    assert "concept registry" not in ask(mixtral, question)["answer"]


@pytest.mark.parametrize("question", ["What is the context length of Mixtral?", "What is the vocabulary size of Mixtral?", "How many experts does Mixtral use?"])
def test_values_the_paper_states_are_still_answered(mixtral, question):
    answer = ask(mixtral, question)
    assert answer["citations"] and "could not find" not in answer["answer"].lower()


@pytest.mark.parametrize("question", ["What is dropout?", "What is DPO?"])
def test_plain_definition_questions_are_unchanged(mixtral, question):
    answer = ask(mixtral, question)
    assert answer["answer"].strip() and "concept registry" not in answer["answer"]
