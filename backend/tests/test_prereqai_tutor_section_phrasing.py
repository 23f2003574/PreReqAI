"""Everyday questions about a paper's standard parts reach that part: "What are the conclusions?", "What does the paper conclude?", "What is the abstract about?". A paper with no Conclusion
section answers from its closing Discussion and says so; concept questions keep their routes (23 Dec 2026)."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.platform import platform
from backend.session import session_manager
from backend.tutor.rule_based_tutor import _SECTION_EVERYDAY

pytestmark = pytest.mark.prereqai
client = TestClient(app, base_url="http://localhost")
PAPERS = "backend/prereqai_eval/benchmark/pdfs/"


@pytest.fixture(scope="module")
def sessions(tmp_path_factory):
    patch = pytest.MonkeyPatch()
    patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
    session_manager.sessions.clear()
    yield {name: platform.analyze(PAPERS + name + ".pdf")["session_id"] for name in ("dpo", "mixtral")}
    session_manager.sessions.clear()
    patch.undo()


def ask(sid, question):
    return client.post(f"/api/session/{sid}/question", json={"question": question}).json()["responses"][0]


@pytest.mark.parametrize("question", ["What are the conclusions?", "What does the paper conclude?", "What is the conclusion about?"])
def test_conclusion_questions_quote_the_conclusion_section(sessions, question):
    answer = ask(sessions["mixtral"], question)
    assert "6 Conclusion" in answer["answer"] and answer["citations"] and all(c["section"] == "6 Conclusion" for c in answer["citations"])


@pytest.mark.parametrize("question", ["What are the conclusions?", "What does the paper conclude?", "What does the conclusion say?"])
def test_without_a_conclusion_the_closing_discussion_is_used_and_named(sessions, question):
    answer = ask(sessions["dpo"], question)
    assert "no section called Conclusion" in answer["answer"] and "7 Discussion" in answer["answer"] and all(c["section"] == "7 Discussion" for c in answer["citations"])


@pytest.mark.parametrize("name", ["dpo", "mixtral"])
def test_the_abstract_question_quotes_the_abstract(sessions, name):
    answer = ask(sessions[name], "What is the abstract about?")
    assert "not in PreReqAI's built-in concept registry" not in answer["answer"] and answer["citations"] and answer["citations"][0]["section"] == "Abstract"


@pytest.mark.parametrize("question", ["What is the attention mechanism about?", "What is the transformer about?", "What are the experts?", "What does attention conclude about tokens?"])
def test_concept_questions_are_not_section_questions(question):
    assert _SECTION_EVERYDAY.search(question.lower()) is None


def test_a_missing_part_is_still_declined(sessions):
    assert "no section I can match" in ask(sessions["mixtral"], "What does the discussion section say?")["answer"]
