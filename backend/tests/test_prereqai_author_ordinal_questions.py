"""Ordinal author questions are answered from the PDF's metadata list (audit 26 Dec 2026): "Who is the first author?" got a concept definition or a refusal although the
metadata names Albert Q. Jiang first. A question about the first expert is not an author question."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.tutor import rule_based_tutor
from backend.tutor.rule_based_tutor import RuleBasedTutor

pytestmark = pytest.mark.prereqai
PDF = "backend/prereqai_eval/benchmark/pdfs/mixtral.pdf"


@pytest.fixture(scope="module")
def ask(tmp_path_factory):
    patch = pytest.MonkeyPatch()
    patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
    patch.delenv("PREREQAI_PROFILE_DIR", raising=False)
    client = TestClient(app, base_url="http://localhost")
    with open(PDF, "rb") as handle:
        session = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]
    yield lambda question: client.post(f"/api/session/{session}/question", json={"question": question}).json()["responses"][0]
    patch.undo()


@pytest.mark.parametrize("question, name", [("Who is the first author of this paper?", "Albert Q. Jiang"), ("Who is the paper's second author?", "Alexandre Sablayrolles"),
                                            ("Who is the last author?", "William El Sayed"), ("Who are the first three authors?", "Antoine Roux")])
def test_ordinal_author_questions_name_the_listed_author(ask, question, name):
    response = ask(question)
    assert name in response["answer"] and "metadata" in response["answer"]
    assert any(c.get("passage_id") == "metadata~authors" for c in response.get("citations", []))


def test_the_first_three_authors_are_named_in_order(ask):
    answer = ask("Who are the first three authors?")["answer"]
    assert answer.index("Albert Q. Jiang") < answer.index("Alexandre Sablayrolles") < answer.index("Antoine Roux") and "Arthur Mensch" not in answer


def test_the_first_expert_is_not_an_author_question(ask):
    assert "author" not in ask("Who is the first expert chosen?")["answer"].lower()


def _two_authors(question):
    paper = SimpleNamespace(metadata=SimpleNamespace(author="Ada Lovelace and Charles Babbage", title="Notes"))
    match = rule_based_tutor._AUTHOR_ORDINAL_QUESTION.search(question)
    assert match, question
    return RuleBasedTutor._author_ordinal_answer(paper, match, lambda *args, **kwargs: None)


def test_a_two_author_paper_says_there_are_two():
    assert "only 2 authors" in _two_authors("Who are the first three authors?")
    assert "no third author" in _two_authors("Who is the third author?")
    assert _two_authors("Who is the last author?").endswith("is Charles Babbage.")


def test_the_whole_author_list_is_unchanged(ask):
    assert ask("Who are the authors of this paper?")["answer"].startswith("“Mixtral of Experts” is by Albert Q. Jiang, Alexandre Sablayrolles")
