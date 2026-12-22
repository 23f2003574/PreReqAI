"""Questions about the paper itself (title, number of authors, venue, date, arXiv id) are answered from its metadata and first page, with a citation, or declined; never from passage
search, which quoted a Reddit post's "TITLE:" line for DPO (23 Dec 2026)."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.platform import platform
from backend.session import session_manager
from backend.tutor.rule_based_tutor import RuleBasedTutor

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


@pytest.mark.parametrize("question", ["What is the title of this paper?", "What is the paper called?", "What's the paper's title?"])
def test_the_title_comes_from_the_metadata_not_a_dataset_example(sessions, question):
    answer = ask(sessions["dpo"], question)
    assert "Direct Preference Optimization: Your Language Model is Secretly a Reward Model" in answer["answer"] and "TITLE:" not in answer["answer"] and "girl" not in answer["answer"]
    assert ask(sessions["mixtral"], question)["answer"].startswith("The paper's title is “Mixtral of Experts”")


def test_the_number_of_authors(sessions):
    assert "has 6 authors" in ask(sessions["dpo"], "How many authors does this paper have?")["answer"]
    assert "has 26 authors" in ask(sessions["mixtral"], "How many authors wrote this paper?")["answer"]


@pytest.mark.parametrize("question", ["Where was this paper published?", "Which venue is this paper from?", "When was this paper published?"])
def test_venue_and_date_come_from_the_first_page_with_a_citation(sessions, question):
    answer = ask(sessions["dpo"], question)
    assert "NeurIPS 2023" in answer["answer"] and "Conference on Neural Information Processing Systems" in answer["answer"] and answer["citations"]


def test_a_paper_without_a_venue_says_so_and_gives_its_arxiv_date(sessions):
    where = ask(sessions["mixtral"], "Where was this paper published?")["answer"]
    assert "do not state a conference or journal" in where and "will not guess" in where
    assert "2401.04088" in ask(sessions["mixtral"], "When was this paper published?")["answer"]
    assert "2401.04088v1" in ask(sessions["mixtral"], "What is the arXiv id of this paper?")["answer"]


def test_the_author_question_keeps_its_own_answer(sessions):
    assert "is by Rafael Rafailov" in ask(sessions["dpo"], "Who are the authors?")["answer"]


def test_concept_questions_are_not_taken_for_metadata(sessions):
    assert "title" not in ask(sessions["dpo"], "What is DPO?")["answer"].lower()[:40]


def test_missing_metadata_is_declined_not_guessed():
    paper = SimpleNamespace(metadata=SimpleNamespace(title="", author=""), pages=[SimpleNamespace(page_number=1, text="TITLE: The girl I have been seeing")])
    assert "gives no title" in RuleBasedTutor._paper_metadata_answer(paper, "What is the title of this paper?")
    assert "cannot count" in RuleBasedTutor._paper_metadata_answer(paper, "How many authors does this paper have?")
    assert "will not guess" in RuleBasedTutor._paper_metadata_answer(paper, "When was this paper published?")
    assert RuleBasedTutor._paper_metadata_answer(paper, "What is attention?") == ""
