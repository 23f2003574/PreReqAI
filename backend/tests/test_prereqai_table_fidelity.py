"""Table extraction coverage and fidelity: side-by-side tables, stacked headers, duplicate rows, body text that must not become a table, and cell-level provenance checks."""
from types import SimpleNamespace

import pytest

pytest.importorskip("reportlab")

from reportlab.pdfgen import canvas as rl  # noqa: E402

from backend.parsing import geometry_tables  # noqa: E402
from backend.parsing.table_extractor import TableExtractor  # noqa: E402

pytestmark = pytest.mark.prereqai
PROSE = ["We study how well deep networks transfer to new tasks and report all of the results below.", "The experiments follow the protocol of the original benchmark and use the same optimiser."]


def _pdf(path, draw):
    c = rl.Canvas(str(path), pagesize=(612, 792), invariant=1)
    c.setFont("Helvetica", 9)
    draw(c)
    c.save()
    return str(path)


def _prose(c, x, y, lines, count=1):
    for _ in range(count):
        for line in lines:
            c.drawString(x, y, line)
            y -= 12
    return y


def _extract(path):
    holder = SimpleNamespace(tables=[])
    TableExtractor().extract(path, holder)
    return holder.tables


def _side_by_side(c):
    """A small table in the right half of a one-column page, with prose on its left on the same lines, and its caption below it."""
    y = 700
    for index, row in enumerate([["Setting", "Value"], ["vocab_size", "32000"], ["context_len", "8192"], ["window_size", "4096"]]):
        c.drawString(60, y, f"Prose line {index} continues across the left part of the page with ordinary words")
        c.drawString(400, y, row[0])
        c.drawString(470, y, row[1])
        y -= 14
    c.drawString(400, y - 4, "Table 1: Model settings.")
    _prose(c, 60, y - 40, PROSE, 3)


def test_a_table_beside_prose_is_recovered_with_page_and_box_provenance(tmp_path):
    [table] = _extract(_pdf(tmp_path / "side.pdf", _side_by_side))
    assert table.detected and table.source == "geometry" and table.label == "1"
    assert [r[0] for r in table.rows][:2] == ["Setting", "vocab_size"] and table.rows[1][1] == "32000" and len(table.rows) == 4
    assert all(p["page"] == 1 and len(p["bbox"]) == 4 for p in table.row_provenance) and len(table.row_provenance) == len(table.rows)


def _stacked_header(c):
    c.drawString(60, 720, "Table 2: Scores on two benchmarks.")
    for x, text in ((200, "Benchmark"), (330, "Benchmark")):
        c.drawString(x, 700, text)
    for x, text in ((60, "Model"), (200, "MT Bench"), (330, "MMLU")):
        c.drawString(x, 688, text)
    for x, text in ((200, "(5-shot)"), (330, "(0-shot)")):
        c.drawString(x, 676, text)
    for y, row in ((660, ["Alpha", "6.86", "70.1"]), (646, ["Beta", "8.32", "62.5"]), (632, ["Gamma", "8.30", "71.0"])):
        for x, text in zip((60, 200, 330), row):
            c.drawString(x, y, text)
    _prose(c, 60, 560, PROSE, 3)


def test_a_table_with_a_header_spread_over_several_lines_keeps_its_data_rows(tmp_path):
    [table] = _extract(_pdf(tmp_path / "stack.pdf", _stacked_header))
    assert table.detected and ["Alpha", "6.86", "70.1"] in table.rows and ["Gamma", "8.30", "71.0"] in table.rows


def _duplicates(c):
    c.drawString(60, 720, "Table 3: Repeated measurements.")
    for y, row in ((700, ["Run", "Score"]), (686, ["A", "0.5"]), (672, ["A", "0.5"]), (658, ["B", "0.7"])):
        c.drawString(60, y, row[0])
        c.drawString(190, y, row[1])
    _prose(c, 60, 600, PROSE, 3)


def test_duplicate_rows_are_kept_and_flagged_explicitly_never_silently_dropped(tmp_path):
    [table] = _extract(_pdf(tmp_path / "dup.pdf", _duplicates))
    assert table.rows.count(["A", "0.5"]) == 2 and len(table.rows) == 4
    flags = [p.get("duplicate_of") for p in table.row_provenance]
    assert flags[1] is None and flags[2] == 1 and flags[3] is None


def _body_text_only(c):
    _prose(c, 60, 720, PROSE, 3)
    c.drawString(60, 640, "Table 4: A caption with only ordinary body text around it.")
    _prose(c, 60, 620, PROSE, 3)


def test_ordinary_body_text_never_becomes_a_table(tmp_path):
    [table] = _extract(_pdf(tmp_path / "prose.pdf", _body_text_only))
    assert not table.detected and table.rows == []


def _two_tables(c):
    c.drawString(60, 740, "Table 5: First table.")
    for y, row in ((720, ["K", "V"]), (706, ["a", "1"]), (692, ["b", "2"])):
        c.drawString(60, y, row[0])
        c.drawString(190, y, row[1])
    _prose(c, 60, 640, PROSE, 2)
    c.drawString(60, 560, "Table 6: Second table.")
    for y, row in ((540, ["P", "Q"]), (526, ["c", "3"]), (512, ["d", "4"])):
        c.drawString(60, y, row[0])
        c.drawString(190, y, row[1])


def test_each_caption_keeps_its_own_table(tmp_path):
    first, second = _extract(_pdf(tmp_path / "two.pdf", _two_tables))
    assert (first.label, first.rows[1]) == ("5", ["a", "1"]) and (second.label, second.rows[1]) == ("6", ["c", "3"])


def test_the_integrity_checker_names_each_violation():
    words = [(0, 0, 10, 10, "Model"), (50, 0, 60, 10, "Score"), (0, 14, 10, 24, "A"), (50, 14, 60, 24, "0.5")]
    rows, provenance = [["Model", "Score"], ["A", "0.5"]], [{"bbox": (0, 0, 60, 10), "page": 1}, {"bbox": (0, 14, 60, 24), "page": 1}]
    assert geometry_tables.integrity_violations(rows, provenance, {1: words}) == []
    assert geometry_tables.integrity_violations([["Model", "Score"], ["A", "9.9"]], provenance, {1: words})[0].startswith("cell not on the cited page")
    assert any("columns" in v for v in geometry_tables.integrity_violations([["Model", "Score"], ["A"]], provenance, {1: words}))
    assert any("provenance" in v for v in geometry_tables.integrity_violations(rows, provenance[:1], {1: words}))


def test_every_extracted_table_of_the_corpus_passes_the_cell_provenance_invariants():
    from backend.prereqai_eval import caption_eval

    report = caption_eval.evaluate()
    assert report["cell_violations"] == 0 and report["tables_checked"] > 0
    assert report["tables_with_rows"] >= 30 and report["table_rows"] >= 0.57  # 30 of 51 captions measured (26 before); 21 remain, 19 of them tables of sentence-long cells (chain-of-thought and DPO example tables), rejected on purpose
