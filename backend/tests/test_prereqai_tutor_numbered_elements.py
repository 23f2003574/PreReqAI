"""A question about a numbered figure, table or section gets that very part of the paper with its page and a citation; a number the paper does not have is said to be missing, never replaced by another part."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.pipeline import ResearchPaperPipeline
from backend.session import session_manager
from backend.tutor.numbered_elements import asked_elements, look_up

pytestmark = pytest.mark.prereqai
PDFS = "backend/prereqai_eval/benchmark/pdfs/"
client = TestClient(app, base_url="http://localhost")


@pytest.fixture(scope="module")
def papers():
    return {name: ResearchPaperPipeline().run(f"{PDFS}{name}.pdf").paper for name in ("dpo", "mixtral")}


@pytest.fixture(scope="module")
def ask():
    with open(f"{PDFS}dpo.pdf", "rb") as handle:
        session = client.post("/api/prerequisites/analyze", files={"paper": ("dpo.pdf", handle, "application/pdf")}).json()["session_id"]
    yield lambda question: client.post(f"/api/session/{session}/question", json={"question": question}).json()["responses"][0]
    session_manager.delete(session)


@pytest.mark.parametrize("question, elements, specific", [
    ("What does Figure 2 show?", [("figure", "2")], False),
    ("explain fig. 3b", [("figure", "3")], False),
    ("Compare Figures 7 and 9", [("figure", "7"), ("figure", "9")], False),
    ("What is in Table 1?", [("table", "1")], False),
    ("What does section 5.2 say?", [("section", "5.2")], False),
    ("Summarize appendix c.1", [("section", "C.1")], False),
    ("What is the win rate in Table 1?", [("table", "1")], True),
    ("What does Table 3 of the GPT-4 report show?", [], False),  # another work's table
    ("What does Figure 2 of this paper show?", [("figure", "2")], False),
    ("Which section should I read first?", [], True),
    ("What is in the section I should read?", [], True),
])
def test_the_numbers_a_question_names(question, elements, specific):
    assert asked_elements(question)[0] == elements and (not elements or asked_elements(question)[1] == specific)


@pytest.mark.parametrize("name", ["dpo", "mixtral"])
def test_every_extracted_figure_table_and_numbered_section_is_found_by_its_number(papers, name):
    paper = papers[name]
    for kind, items in (("Figure", paper.figures), ("Table", paper.tables)):
        assert items
        for item in items:
            first = look_up(paper, f"What does {kind} {item.label} show?")[0].passages[0]
            assert first["sentence"].startswith(f"{kind} {item.label}") and first["page_number"] == item.page_number
    text = " ".join(" ".join(p.content.split()) for p in paper.paragraphs)
    for section in paper.sections:
        number = section.title.split()[0]
        if number[0].isdigit():
            found = look_up(paper, f"What does section {number} say?")[0]
            assert section.title in found.note and all(p["section"] == section.title and p["sentence"] in text for p in found.passages)


def test_a_figure_answer_quotes_its_caption_and_what_the_paper_says_about_it_with_citations(ask):
    reply = ask("What does Figure 2 show?")
    assert "caption of Figure 2, page 7" in reply["answer"] and "Figure 2 shows the reward-KL frontier" in reply["answer"]
    assert reply["grounding"] == "evidence" and reply["citations"][0]["page_number"] == 7 and all(c["quote"] in reply["answer"] and c["passage_id"] for c in reply["citations"])


def test_a_section_answer_quotes_that_section_only(ask):
    reply = ask("What does section 6.4 say?")
    assert "human study" in reply["answer"] and {c["section"] for c in reply["citations"]} == {"6.4 Validating GPT-4 judgments with human judgments"}


@pytest.mark.parametrize("question, missing, listed", [("What does Figure 12 show?", "no Figure 12", "1, 2, 3, 4, 5"), ("What is in Table 44?", "no Table 44", "1, 2, 3"), ("What does section 9 say?", "no section 9", "7 Discussion"),
                                                       ("What does section 6.9 say?", "no section 6.9", "6 Experiments"), ("What is the win rate in Table 44?", "no Table 44", "1, 2, 3")])
def test_a_number_the_paper_does_not_have_is_said_to_be_missing(ask, question, missing, listed):
    reply = ask(question)
    assert missing in reply["answer"] and "I will not guess" in reply["answer"] and listed in reply["answer"] and reply["citations"] == []


def test_a_section_without_text_of_its_own_names_its_subsections_and_an_unread_caption_is_admitted():
    paper = SimpleNamespace(sections=[SimpleNamespace(title="3 Method"), SimpleNamespace(title="3.1 Data")], tables=[], figures=[SimpleNamespace(label="1", caption="", page_number=2)],
                            paragraphs=[SimpleNamespace(content="We collect text.", section_title="3.1 Data", page_number=4)])
    assert "no text of its own" in look_up(paper, "What does section 3 say?")[0].note and "3.1 Data" in look_up(paper, "What does section 3 say?")[0].note
    assert "could not read its caption" in look_up(paper, "What does Figure 1 show?")[0].note and look_up(paper, "What does Figure 1 show?")[0].passages == []


def test_equations_references_named_sections_and_definitions_are_answered_as_before(ask):
    assert "quation" in ask("What does equation 7 say?")["answer"] and "reference" in ask("What is [12]?")["answer"].lower()
    assert "1 Introduction" in ask("Summarize the introduction section")["answer"] and "caption of" not in ask("What is the DPO loss?")["answer"]
