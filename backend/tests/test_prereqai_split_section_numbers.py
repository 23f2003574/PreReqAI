"""A section number printed apart from its title ("A.4" and "Deriving the Gradient of the DPO Objective" on one row of DPO page 17) stays the heading's number: the text layer keeps it beside
its title, and a number alone on the line before a title is joined to it. Equation tags, table columns and bare numbers never become headings (23 Dec 2026)."""
import pymupdf
import pytest

from backend.ingestion.pdf_ingestion_engine import _lines_in_column_order
from backend.parsing.scientific_section_parser import join_split_numbers
from backend.platform import platform
from backend.session import session_manager

pytestmark = pytest.mark.prereqai
DPO = "backend/prereqai_eval/benchmark/pdfs/dpo.pdf"


def test_a_number_alone_on_its_line_is_joined_to_the_title_without_moving_any_offset():
    text = "body\n(20)\nA.4\nDeriving the Gradient of the DPO Objective\nIn this section we derive it.\n"
    joined = join_split_numbers(text)
    assert len(joined) == len(text) and "\nA.4 Deriving the Gradient of the DPO Objective\n" in joined and "(20)\n" in joined


@pytest.mark.parametrize("text", [
    "0.5\n1.2\nTotal Score Here\n",  # a bare decimal in a column of numbers
    "62.4\n3.2\nAverage Win Rate\n71.0\n",  # a table column
    "(20)\nDeriving the Gradient\n",  # an equation tag
    "17\nDeriving the Gradient\n",  # a page number
    "A.4\nthe gradient is computed as follows.\n",  # not a title
    "3.2\nResults\n",  # a one-word line is too ambiguous
])
def test_numbers_that_are_not_heading_numbers_are_left_alone(text):
    assert join_split_numbers(text) == text


def _two_column_page_with_a_split_heading():
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    for row in range(6):
        page.insert_text((110, 100 + row * 12), f"left column line {row}", fontsize=9)
        page.insert_text((330, 100 + row * 12), f"right column line {row}", fontsize=9)
    page.insert_text((108, 190), "A.4", fontsize=10)
    page.insert_text((133, 190), "Deriving the Gradient of the DPO Objective In Full", fontsize=10)
    page.insert_text((108, 210), "In this section we derive the gradient of the objective, which spans the whole width of the page here.", fontsize=9)
    return document


def test_the_reading_order_keeps_a_heading_number_with_its_title():
    document = _two_column_page_with_a_split_heading()
    text = _lines_in_column_order(document[0]) or document[0].get_text("text")
    assert "A.4\nDeriving the Gradient" in text or "A.4 Deriving the Gradient" in text


@pytest.fixture(scope="module")
def dpo(tmp_path_factory):
    patch = pytest.MonkeyPatch()
    patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
    session_manager.sessions.clear()
    yield session_manager.get(platform.analyze(DPO)["session_id"])
    session_manager.sessions.clear()
    patch.undo()


def test_dpo_appendix_sections_keep_their_numbers(dpo):
    titles = [s.title for s in dpo.paper.sections]
    assert "A.4 Deriving the Gradient of the DPO Objective" in titles and "Deriving the Gradient of the DPO Objective" not in titles
    appendix = [t for t in titles if t[:2] in ("A.", "C.", "D.")]
    assert appendix == sorted(appendix, key=lambda t: (t[0], int(t[2:].split()[0])))


def test_dpo_main_sections_are_unchanged(dpo):
    numbered = [s.title.split()[0] for s in dpo.paper.sections if s.title[:1].isdigit() and "." not in s.title.split()[0]]
    assert numbered[:7] == ["1", "2", "3", "4", "5", "6", "7"]


def test_the_tutor_finds_appendix_a4(dpo):
    from fastapi.testclient import TestClient

    from backend.main import app

    answer = TestClient(app, base_url="http://localhost").post(f"/api/session/{dpo.session_id}/question", json={"question": "What does appendix A.4 say?"}).json()["responses"][0]
    assert "no section A.4" not in answer["answer"] and "A.4 Deriving the Gradient" in answer["answer"]
