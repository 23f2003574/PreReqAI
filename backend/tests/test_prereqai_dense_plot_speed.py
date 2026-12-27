"""Dense scatter plots (DeepSurv took minutes in the table extractor): a page of plots is ruled out from MuPDF's drawings and never loaded into pdfplumber, and a ruled table beside a plot is still found."""
import random
from types import SimpleNamespace

import pymupdf
import pytest

from backend.parsing import table_extractor
from backend.parsing.table_extractor import TableExtractor

pytestmark = pytest.mark.prereqai


def _pdf(path, with_table):
    draw = random.Random(1)
    document = pymupdf.open()
    page = document.new_page()
    shape = page.new_shape()
    for _ in range(300):
        shape.draw_circle((draw.uniform(80, 500), draw.uniform(400, 700)), 1.5)
        shape.finish(color=(0, 0, 1), fill=(0, 0, 1), width=0.3)
    shape.draw_rect((75, 395, 510, 705))
    shape.finish(color=(0, 0, 0))
    shape.commit()
    if with_table:
        for row in range(4):
            page.draw_line((80, 100 + 20 * row), (280, 100 + 20 * row))
        for column in range(3):
            page.draw_line((80 + 100 * column, 100), (80 + 100 * column, 160))
        for row in range(3):
            for column in range(2):
                page.insert_text((85 + 100 * column, 115 + 20 * row), f"r{row}c{column}", fontsize=10)
    document.save(path)
    return str(path)


def test_a_page_of_scatter_plots_is_never_loaded_into_pdfplumber(tmp_path, monkeypatch):
    path = _pdf(tmp_path / "plot.pdf", with_table=False)

    def unexpected(*args, **kwargs):
        raise AssertionError("pdfplumber was opened for a page that holds no table")

    monkeypatch.setattr(table_extractor.pdfplumber, "open", unexpected)
    assert TableExtractor().extract(path, SimpleNamespace(tables=None)).tables == []


def test_a_ruled_table_beside_a_plot_is_still_found(tmp_path):
    path = _pdf(tmp_path / "both.pdf", with_table=True)
    tables = TableExtractor().extract(path, SimpleNamespace(tables=None)).tables
    assert [t.rows for t in tables] == [[["r0c0", "r0c1"], ["r1c0", "r1c1"], ["r2c0", "r2c1"]]]
