"""A named section ('Summarize the discussion section') and a limitations question ('What are the limitations of DPO?') are answered from the paper's own sentences with section, page and evidence; a section or limitations passage the paper lacks is said to be missing; another method's limitations and ordinary concept questions are left alone."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.platform import platform
from backend.session import session_manager

pytestmark = pytest.mark.prereqai


@pytest.fixture
def paper(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path))
    monkeypatch.delenv("PREREQAI_TUTOR_PROVIDER", raising=False)
    session_manager.sessions.clear()
    made = {}

    def session(name):
        if name not in made:
            made[name] = platform.analyze(f"backend/prereqai_eval/benchmark/pdfs/{name}.pdf")["session_id"]
        return made[name]
    yield session
    session_manager.sessions.clear()


def ask(session, question):
    return TestClient(app, base_url="http://localhost").post(f"/api/session/{session}/question", json={"question": question}).json()["responses"][0]


def test_the_limitations_question_quotes_the_limitations_passage(paper):
    answer = ask(paper("dpo"), "What are the limitations of DPO?")
    assert answer["grounding"] == "evidence" and answer["citations"]
    assert all(c["section"] == "7 Discussion" and c["page_number"] == 10 for c in answer["citations"])
    assert "Limitations & Future Work" in answer["answer"] and "Direct Preference Optimization:" not in answer["answer"][:60]


def test_a_named_section_is_summarised_from_that_section(paper):
    answer = ask(paper("dpo"), "Summarize the discussion section")
    assert answer["citations"] and {c["section"] for c in answer["citations"]} == {"7 Discussion"}
    conclusion = ask(paper("mixtral"), "Summarize the conclusion section")
    assert conclusion["citations"] and {c["section"] for c in conclusion["citations"]} == {"6 Conclusion"}


def test_a_section_the_paper_lacks_is_reported_not_replaced_by_another(paper):
    answer = ask(paper("dpo"), "What does the results section say?")
    assert answer["citations"] == [] and "no section I can match" in answer["answer"] and "7 Discussion" in answer["answer"]


def test_a_missing_conclusion_is_answered_from_the_closing_discussion_and_says_so(paper):  # 23 Dec 2026: the closing section, named, instead of no answer
    answer = ask(paper("dpo"), "What does the conclusion say?")
    assert "no section called Conclusion" in answer["answer"] and {c["section"] for c in answer["citations"]} == {"7 Discussion"}
    assert not any("%" in c["quote"] for c in answer["citations"])


def test_missing_limitations_are_not_invented(paper):
    answer = ask(paper("mixtral"), "What are the limitations of Mixtral?")
    assert answer["citations"] == [] and "will not guess" in answer["answer"]


def test_another_methods_limitations_and_plain_concept_questions_are_untouched(paper):
    other = ask(paper("dpo"), "What are the limitations of RLHF?")
    assert "Limitations & Future Work" not in other["answer"] and other["grounding"] == ""
    assert ask(paper("dpo"), "What is the Bradley-Terry model?")["answer"].startswith("Bradley-Terry Model")
