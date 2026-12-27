"""Real plot pages (DeepSurv, 27 Dec 2026): panels and colour bars look like a ruled table, so pages without a grid near a table caption are left out, and tens of thousands of points are grouped without comparing every pair."""
import random
from types import SimpleNamespace

import pymupdf
import pytest

from backend.parsing.figure_extractor import FigureExtractor
from backend.parsing.table_extractor import TableExtractor

pytestmark = pytest.mark.prereqai


def _grid(page, top):
    for row in range(4):
        page.draw_line((80, top + 20 * row), (280, top + 20 * row))
    for column in range(3):
        page.draw_line((80 + 100 * column, top), (80 + 100 * column, top + 60))
    for row in range(3):
        for column in range(2):
            page.insert_text((85 + 100 * column, top + 15 + 20 * row), f"r{row}c{column}", fontsize=10)


def _pdf(path):
    document = pymupdf.open()
    first = document.new_page()
    first.insert_text((80, 90), "Table 1: Results of all models.", fontsize=10)
    _grid(first, 100)
    second = document.new_page()
    _grid(second, 100)
    second.insert_text((80, 180), "Figure 1: Panels that look like a table.", fontsize=10)
    third = document.new_page()
    third.insert_text((80, 90), "Table 2: A table whose rows are not ruled.", fontsize=10)
    _grid(third, 500)
    document.save(path)
    return str(path)


def test_only_a_grid_near_a_table_caption_is_loaded(tmp_path, monkeypatch):
    path = _pdf(tmp_path / "panels.pdf")
    captions = TableExtractor._captions(path)
    assert TableExtractor._pages_with_table_edges(path, captions) == {1}
    assert TableExtractor._pages_with_table_edges(path) == {1, 2, 3}
    fast = TableExtractor().extract(path, SimpleNamespace(tables=None)).tables
    monkeypatch.setattr(TableExtractor, "_pages_with_table_edges", classmethod(lambda cls, _path, _captions=None: None))  # examine every page
    exhaustive = TableExtractor().extract(path, SimpleNamespace(tables=None)).tables
    assert fast == exhaustive and [t.label for t in fast] == ["1", "2"]


def _pairwise(rects, gap):
    groups = []
    for rect in rects:
        near = [g for g in groups if any(rect[0] <= r[2] + gap and r[0] <= rect[2] + gap and rect[1] <= r[3] + gap and r[1] <= rect[3] + gap for r in g)]
        groups = [g for g in groups if g not in near] + [[rect] + [r for g in near for r in g]]
    return sorted(((min(r[0] for r in g), min(r[1] for r in g), max(r[2] for r in g), max(r[3] for r in g)), len(g)) for g in groups)


def test_grouping_matches_a_comparison_of_every_pair():
    draw = random.Random(5)
    for _ in range(150):
        rects = []
        for _ in range(draw.randint(1, 40)):
            x, y = draw.uniform(-20, 300), draw.uniform(-20, 300)
            width, height = draw.choice([(3, 3), (0, 0), (120, 1), (1, 120), (60, 50)])
            rects.append((x, y, x + width, y + height))
        assert sorted(FigureExtractor._clusters(rects, 4.0)) == _pairwise(rects, 4.0)
