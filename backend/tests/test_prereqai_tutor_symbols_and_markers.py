"""'What does pi_ref stand for?' and 'What is [12]?' are answered from the paper itself: the sentence that introduces the symbol (glossary first), the parsed bibliography entry of the marker, both as structured evidence; an unresolved symbol or marker says so, and ordinary words and concepts are never treated as symbols."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.platform import platform
from backend.session import session_manager
from backend.tutor.rule_based_tutor import _BRACKET_QUESTION, _SYMBOL_QUESTION

pytestmark = pytest.mark.prereqai


@pytest.fixture(scope="module")
def dpo(tmp_path_factory):
    import os

    folder = tmp_path_factory.mktemp("sessions")
    old = os.environ.get("PREREQAI_SESSION_DIR")
    os.environ["PREREQAI_SESSION_DIR"] = str(folder)
    session_manager.sessions.clear()
    try:
        yield platform.analyze("backend/prereqai_eval/benchmark/pdfs/dpo.pdf")["session_id"]
    finally:
        session_manager.sessions.clear()
        if old is None:
            os.environ.pop("PREREQAI_SESSION_DIR", None)
        else:
            os.environ["PREREQAI_SESSION_DIR"] = old


def ask(session, question):
    return TestClient(app, base_url="http://localhost").post(f"/api/session/{session}/question", json={"question": question}).json()["responses"][0]


@pytest.mark.parametrize("question", ["What does pi_ref stand for?", "What does \u03c0_ref denote?"])
def test_a_subscripted_symbol_resolves_to_the_sentence_that_introduces_it(dpo, question):
    answer = ask(dpo, question)
    assert "reference policy \u03c0ref" in answer["answer"] and answer["grounding"] == "evidence"
    assert answer["citations"][0]["section"] == "3 Preliminaries" and answer["citations"][0]["page_number"] == 4


@pytest.mark.parametrize("question", ["What does sigma denote?", "What is beta?"])
def test_a_spelled_greek_letter_uses_the_paper_glossary(dpo, question):
    answer = ask(dpo, question)
    assert answer["answer"].startswith("In this paper") and answer["citations"]


def test_an_unintroduced_symbol_is_unresolved(dpo):
    answer = ask(dpo, "What does zeta denote?")
    assert "will not guess" in answer["answer"] and answer["citations"] == []


def test_a_bracket_marker_resolves_to_its_bibliography_entry(dpo):
    answer = ask(dpo, "What is [12]?")
    assert answer["answer"].startswith("Reference [12] is") and answer["citations"][0]["passage_id"] == "reference~12"
    missing = ask(dpo, "What is [999]?")
    assert "no reference [999]" in missing["answer"] and missing["citations"] == []


def test_ordinary_words_and_concepts_are_not_symbols(dpo):
    assert not _SYMBOL_QUESTION.match("What is the capital of France?")
    for question in ("What is attention?", "What does the reward model mean?"):
        assert "introduces" not in ask(dpo, question)["answer"]
    assert not _BRACKET_QUESTION.match("What is the result in [12] about?")
