"""Labelled-record tables (example boxes drawn without ruling lines) are read as rows of [label, passage], with every cell made of the page's own words.

Before this, a captioned example box ("QUESTION: ... / MODEL ANSWER: ...", or "Prompt | ...", "DPO | ..." in a left gutter) was kept with no rows: 0 of 12 prose-sample tables of the six shipped PDFs had rows. The
reader is backend/parsing/record_tables.py; these generated PDFs fix its behaviour exactly, and the shipped-PDF numbers are in caption_eval (benchmark and held-out apart) and the gate."""
from types import SimpleNamespace

import pymupdf
import pytest

from backend.parsing import geometry_tables
from backend.parsing.table_extractor import TableExtractor

pytestmark = pytest.mark.prereqai


def _pdf(path, lines):
    """A one-page PDF with `lines` [(x, y, text)] in Helvetica 9 pt."""
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    for x, y, text in lines:
        page.insert_text((x, y), text, fontsize=9, fontname="helv")
    document.save(path)
    document.close()
    return path


def _tables(path):
    holder = SimpleNamespace(tables=[])
    TableExtractor().extract(str(path), holder)
    return holder.tables


INLINE = [(108, 100, "Table 1: Examples of answers produced by the model."),
          (114, 120, "QUESTION: Ann has 3 apples and buys 2 more. How many apples does she have?"),
          (114, 132, "MODEL ANSWER (CORRECT): Ann starts with 3 apples. She buys 2 more, so 3 + 2 = 5."),
          (114, 143, "The answer is 5."),
          (114, 157, "QUESTION: A train leaves at noon and travels for 3 hours. When does it arrive?"),
          (114, 169, "MODEL ANSWER (INCORRECT): The train travels 3 hours after noon, which is 2 pm."),
          (108, 200, "Although the model is mostly right on these questions, it sometimes slips on arithmetic."),
          (108, 211, "We discuss these errors in the next section of the appendix.")]


def test_an_inline_labelled_example_box_gives_exact_rows_with_provenance(tmp_path):
    table = _tables(_pdf(tmp_path / "inline.pdf", INLINE))[0]
    assert table.label == "1" and table.detected and table.source == "geometry"
    assert table.rows == [["QUESTION:", "Ann has 3 apples and buys 2 more. How many apples does she have?"],
                          ["MODEL ANSWER (CORRECT):", "Ann starts with 3 apples. She buys 2 more, so 3 + 2 = 5. The answer is 5."],
                          ["QUESTION:", "A train leaves at noon and travels for 3 hours. When does it arrive?"],
                          ["MODEL ANSWER (INCORRECT):", "The train travels 3 hours after noon, which is 2 pm."]]  # the paragraph after the box is not a row
    assert all(p["layout"] == "labelled_records" and p["page"] == 1 for p in table.row_provenance)
    with pymupdf.open(tmp_path / "inline.pdf") as document:
        words = {1: [(w[0], w[1], w[2], w[3], w[4]) for w in document[0].get_text("words")]}
    assert geometry_tables.integrity_violations(table.rows, table.row_provenance, words) == []


GUTTER = [(114, 90, "Prompt"), (170, 90, "What is the capital of France? Please answer briefly."),
          (170, 101, "Give the city name only."),
          (114, 116, "DPO"), (170, 116, "The capital of France is Paris, a city on the Seine."),
          (114, 131, "Judgment"), (170, 131, "Response A [DPO] answers the question directly and correctly."),
          (108, 152, "Table 2: A sample response to a test prompt, with the judgment."),
          (108, 190, "We now turn to the second experiment, which uses a larger set of prompts.")]


def test_a_gutter_labelled_box_above_its_caption_gives_exact_rows(tmp_path):
    table = _tables(_pdf(tmp_path / "gutter.pdf", GUTTER))[0]
    assert table.label == "2" and table.detected
    assert table.rows == [["Prompt", "What is the capital of France? Please answer briefly. Give the city name only."],
                          ["DPO", "The capital of France is Paris, a city on the Seine."], ["Judgment", "Response A [DPO] answers the question directly and correctly."]]


PROSE = [(72, 90, "Table 3: Results are discussed in the text below."),
         *[(72, 110 + 11 * n, "This left column holds ordinary prose about the method and its results.") for n in range(12)],
         *[(320, 110 + 11 * n, "The right column continues the discussion: Notes and caveats follow here.") for n in range(12)]]


def test_a_caption_over_two_column_prose_gives_no_rows(tmp_path):
    table = _tables(_pdf(tmp_path / "prose.pdf", PROSE))[0]
    assert table.label == "3" and not table.detected and table.rows == []


def test_one_labelled_line_is_not_a_table_and_a_label_alone_is_a_heading(tmp_path):
    lines = [(108, 100, "Table 4: A single example."), (114, 120, "QUESTION: Is one record a table?"), (108, 150, "Some text that follows the example and is ordinary prose.")]
    assert not _tables(_pdf(tmp_path / "one.pdf", lines))[0].detected
    lines = [(108, 100, "Table 5: Headings only."), (114, 120, "QUESTION:"), (114, 132, "ANSWER:")]
    assert not _tables(_pdf(tmp_path / "heading.pdf", lines))[0].detected


def test_without_a_caption_nothing_is_read(tmp_path):
    assert _tables(_pdf(tmp_path / "nocaption.pdf", INLINE[1:])) == []


def test_an_example_box_gives_no_table_row_passages_to_retrieval(tmp_path):
    """Its rows are [label, passage] with no header row: turned into "Table N (...) row QUESTION: ..." passages they were cited as table figures and were not quotations of the page."""
    from backend.evidence import table_row_passages

    tables = _tables(_pdf(tmp_path / "inline.pdf", INLINE))
    assert tables[0].detected and table_row_passages(SimpleNamespace(tables=tables)) == []
