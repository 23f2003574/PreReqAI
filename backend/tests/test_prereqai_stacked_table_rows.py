"""A table ruled only around its header and body (DeepSurv's Table 3) keeps one row per printed row instead of one row holding them all."""
from types import SimpleNamespace

import pymupdf
import pytest

from backend.parsing.table_extractor import TableExtractor, _split_stacked_rows

pytestmark = pytest.mark.prereqai

ROWS = [["Setting", "Linear", "WHAS"], ["Optimizer", "sgd", "adam"], ["Activation", "SELU", "ReLU"], ["Dropout", "0.375", "0.147"], ["Momentum", "0.906", "0.863"]]


def _pdf(path, rules):
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((60, 100), "Table 1: Experimental settings", fontsize=10)
    for rule in rules:
        page.draw_line((60, 110 + 18 * rule), (420, 110 + 18 * rule))
    for column in range(4):
        page.draw_line((60 + 120 * column, 110), (60 + 120 * column, 200))
    for i, row in enumerate(ROWS):
        for j, text in enumerate(row):
            page.insert_text((65 + 120 * j, 123 + 18 * i), text, fontsize=10)
    document.save(path)
    return str(path)


@pytest.mark.parametrize("rules", [(0, 1, 5), range(6)])
def test_a_body_without_inner_rules_reads_like_a_fully_ruled_one(tmp_path, rules):
    tables = TableExtractor().extract(_pdf(tmp_path / "table.pdf", rules), SimpleNamespace(tables=None)).tables
    assert [t.rows for t in tables] == [ROWS]


@pytest.mark.parametrize("row", [
    ["WHAS\n(n = 100)", "0.862\n(0.859, 0.866)"],
    ["a\nb\nc", "1\n2"],
    ["a\nb\nc", None],
])
def test_wrapped_or_uneven_cells_stay_one_row(row):
    assert _split_stacked_rows([["Name", "Value"], row]) == [["Name", "Value"], row]


def test_a_tall_header_is_not_split():
    header = ["a\nb\nc", "d\ne\nf"]
    assert _split_stacked_rows([header, ["1", "2"]]) == [header, ["1", "2"]]


def test_a_subscript_on_its_own_line_does_not_stop_the_split():
    label = "Optimizer\nActivation\nReg\n2\nDropout"
    values = "sgd\nSELU\n1\n0.375"
    rows = _split_stacked_rows([["Setting", "A", "B"], [label, values, values]])
    assert [r[0] for r in rows[1:]] == ["Optimizer", "Activation", "Reg 2", "Dropout"]
    uneven = _split_stacked_rows([["Setting", "A", "B"], [label, values, "x\ny\nz"]])
    assert len(uneven) == 2


def test_a_glyph_that_could_not_be_decoded_takes_the_subscript_after_it():
    rows = _split_stacked_rows([["Setting", "A", "B"], ["Optimizer\n(cid:96) Reg\n2\nDropout", "sgd\n1.9\n0.1", "adam\n4.4\n0.2"]])
    assert [r[0] for r in rows[1:]] == ["Optimizer", "(cid:96)2 Reg", "Dropout"]
