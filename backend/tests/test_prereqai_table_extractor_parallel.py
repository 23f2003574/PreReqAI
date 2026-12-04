import glob
import threading
from types import SimpleNamespace as N

import pdfplumber
import pymupdf
import pytest

from backend.parsing.table_extractor import TableExtractor, _tables_in

pytestmark = pytest.mark.prereqai
PDFS = sorted(glob.glob("backend/prereqai_eval/benchmark/pdfs/*.pdf") + glob.glob("backend/prereqai_eval/heldout/pdfs/*.pdf"))
COT = "backend/prereqai_eval/benchmark/pdfs/chain-of-thought.pdf"


def _reference(path):
    """Every page through pdfplumber, no filter and no pool: what the extractor must return."""
    found = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            found += [(page.page_number, table) for table in page.extract_tables() if table]
    return found


def _extract(path):
    """The grids the extractor detects (before the captions decide which of them are tables of the paper: tests/test_prereqai_caption_extraction.py), with the ids it numbers a caption-less document's tables by."""
    paper = N(tables=[])
    raw = TableExtractor._tables_of_pages(path, sorted(TableExtractor._pages_with_table_edges(path)) or None) if TableExtractor._pages_with_table_edges(path) else []
    TableExtractor().extract(path, paper)
    if any(t.label for t in paper.tables):
        return [(page, rows) for page, rows, _ in raw], list(range(1, len(raw) + 1))
    return [(t.page_number, t.rows) for t in paper.tables], [t.table_id for t in paper.tables]


@pytest.mark.parametrize("path", PDFS)
def test_the_tables_of_every_benchmark_paper_are_identical_to_reading_every_page(path):
    tables, ids = _extract(path)
    assert tables == _reference(path) and ids == list(range(1, len(ids) + 1))


def test_the_page_filter_leaves_out_pages_that_cannot_hold_a_table_and_never_one_that_does():
    drawn = TableExtractor._pages_with_vector_graphics(COT)
    kept = TableExtractor._pages_with_table_edges(COT)
    assert kept < drawn and len(kept) < len(drawn)  # 19 of the 31 pages that draw anything
    assert {page for page, _ in _reference(COT)} <= kept


def test_the_pool_gives_the_serial_result_and_keeps_page_order(monkeypatch):
    pages = sorted(TableExtractor._pages_with_table_edges(COT))
    monkeypatch.setenv("PREREQAI_TABLE_WORKERS", "1")
    serial = TableExtractor._tables_of_pages(COT, pages)
    monkeypatch.setenv("PREREQAI_TABLE_WORKERS", "4")
    assert TableExtractor._workers(len(pages)) >= 1
    assert TableExtractor._tables_of_pages(COT, pages) == serial == _tables_in(COT, pages)
    assert [item[0] for item in serial] == sorted(item[0] for item in serial)


def test_the_extractor_stays_in_this_process_when_a_pool_is_not_safe_or_not_worth_it(monkeypatch):
    monkeypatch.setenv("PREREQAI_TABLE_WORKERS", "4")
    assert TableExtractor._workers(TableExtractor.PARALLEL_MIN_PAGES - 1) == 1  # a short list
    monkeypatch.setenv("PREREQAI_TABLE_WORKERS", "1")
    assert TableExtractor._workers(40) == 1  # switched off
    monkeypatch.setenv("PREREQAI_TABLE_WORKERS", "x")
    assert TableExtractor._workers(40) >= 1
    monkeypatch.setenv("PREREQAI_TABLE_WORKERS", "4")
    stop = threading.Event()
    thread = threading.Thread(target=stop.wait)
    thread.start()
    try:
        assert TableExtractor._workers(40) == 1  # another thread is running: a fork could deadlock
    finally:
        stop.set()
        thread.join()


def test_a_failing_pool_falls_back_to_the_serial_result(monkeypatch):
    import multiprocessing

    pages = sorted(TableExtractor._pages_with_table_edges(COT))
    monkeypatch.setenv("PREREQAI_TABLE_WORKERS", "4")
    monkeypatch.setattr(multiprocessing, "get_context", lambda *a, **k: (_ for _ in ()).throw(OSError("no processes")))
    assert TableExtractor._tables_of_pages(COT, pages) == _tables_in(COT, pages)


def test_a_page_with_a_ruled_grid_is_kept_and_one_with_a_single_rule_is_not(tmp_path):
    grid, rule = tmp_path / "grid.pdf", tmp_path / "rule.pdf"
    for path, draw in ((grid, True), (rule, False)):
        document = pymupdf.open()
        page = document.new_page()
        if draw:
            for y in (100, 130, 160):
                page.draw_line((72, y), (300, y))
            for x in (72, 186, 300):
                page.draw_line((x, 100), (x, 160))
            for row, y in enumerate((115, 145)):
                for col, x in enumerate((80, 194)):
                    page.insert_text((x, y), f"r{row}c{col}")
        else:
            page.draw_line((72, 100), (300, 100))
        document.save(path)
    assert TableExtractor._pages_with_table_edges(str(grid)) == {1} and TableExtractor._pages_with_table_edges(str(rule)) == set()
    assert _extract(str(grid))[0] == _reference(str(grid)) and _extract(str(grid))[0][0][1][0] == ["r0c0", "r0c1"]
    assert _extract(str(rule))[0] == []
