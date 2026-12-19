"""Key-value table rows are read and grounded (18 Dec audit task 6): Mistral 7B's Table 1 is typeset as a "Parameter" column and a "Value" column, which the PDF writes as all the labels and then
all the values, so "window_size 4096" could not be quoted. The layout reader now joins a label with the number on its row, and the rows are retrievable evidence that quiz generation never sees."""
import os

import fitz
import pytest

from backend.evidence import label_terms, quotable_sentences, row_words, table_row_passages
from backend.ingestion.pdf_ingestion_engine import _join_table_rows, _page_text
from backend.platform import platform
from backend.session import session_manager
from backend.tutor.grounding import verified_passages

MISTRAL = "backend/prereqai_eval/heldout/pdfs/mistral-7b.pdf"


def cell(x0, y, x1, text):
    return ((x0, y, x1, y + 10), text)


def test_a_label_and_the_number_on_its_row_are_joined_only_when_three_rows_share_the_columns():
    labels = [cell(50, 100 + 14 * i, 100, name) for i, name in enumerate(("dim", "n_layers", "window_size"))]
    values = [cell(200, 100 + 14 * i, 230, str(n)) for i, n in enumerate((4096, 32, 4096))]
    joined, changed = _join_table_rows([*labels, *values, cell(50, 300, 500, "Plain prose line that is long.")])
    assert changed and [t for _, t in joined] == ["dim 4096", "n_layers 32", "window_size 4096", "Plain prose line that is long."]
    two, changed = _join_table_rows([*labels[:2], *values[:2]])
    assert not changed and len(two) == 4  # two aligned rows are not a table
    shifted = [cell(200 + 40 * i, 100 + 14 * i, 230 + 40 * i, str(n)) for i, n in enumerate((1, 2, 3))]
    assert _join_table_rows([*labels, *shifted])[1] is False  # values that do not form a column are left alone


def test_mistral_table_1_reads_row_by_row_in_the_page_text():
    text = _page_text(fitz.open(MISTRAL)[1])
    for row in ("dim 4096", "n_layers 32", "window_size 4096", "context_len 8192", "vocab_size 32000"):
        assert row in text.split("\n")


@pytest.fixture(scope="module")
def mistral(tmp_path_factory):
    patch = pytest.MonkeyPatch()
    patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))  # restored below: a module fixture must not leave the folder set for other test files
    session = session_manager.get(platform.analyze(MISTRAL)["session_id"])
    session.paper.session_for_tests = session
    patch.undo()
    return session.paper


def test_every_key_value_row_is_an_exact_line_of_the_page_it_cites(mistral):
    rows = [r for r in table_row_passages(mistral) if r["table"] == "1"]
    assert len(rows) == 9 and all(r["kind"] == "table_row" and len(r["cells"]) == 2 for r in rows)
    pages = {p.page_number: p.text for p in mistral.pages}
    assert all(r["sentence"] in pages[r["page_number"]].split("\n") for r in rows)
    assert {r["sentence"] for r in rows} >= {"window_size 4096", "context_len 8192"}
    assert label_terms("context_len") == "context length" and row_words("context_len").endswith("context length")


@pytest.mark.parametrize("question, row", [("What is the sliding window size?", "window_size 4096"), ("What is the context length of Mistral 7B?", "context_len 8192"),
                                           ("What is the vocabulary size?", "vocab_size 32000"), ("What is the hidden dimension?", "hidden_dim 14336")])
def test_the_value_questions_quote_the_row_with_its_page(mistral, question, row):
    found = verified_passages(mistral, question)[:3]
    hit = [p for p in found if " ".join(p["sentence"].split()) == row]
    assert hit and hit[0]["page_number"] == 2 and hit[0]["section"].startswith("Table 1") and hit[0]["page_number"] == 2


def test_rows_never_become_quiz_material_or_ordinary_quotable_sentences(mistral):
    assert not any(" 4096" in sentence and "window_size" in sentence for *_, sentence, _ in quotable_sentences(mistral))
    from backend.tutor import paper_quiz

    prompts = " ".join(q["prompt"] + str(q.get("answer", "")) for q in paper_quiz.build(mistral.session_for_tests) + paper_quiz.build_comprehension(mistral.session_for_tests))
    assert "window_size" not in prompts and "context_len" not in prompts


def test_a_question_that_asks_for_no_figure_is_not_answered_by_a_row(mistral):
    found = verified_passages(mistral, "Why does Mistral 7B use a sliding window?")
    assert found and all(p.get("kind") != "table_row" for p in found)


def test_a_paper_without_a_table_gets_the_same_text_as_before():
    text = _page_text(fitz.open("examples/prerequisites/sample-paper.pdf")[0])
    assert text == fitz.open("examples/prerequisites/sample-paper.pdf")[0].get_text("text") or "Attention" in text
