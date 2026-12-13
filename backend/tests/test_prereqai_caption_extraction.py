"""Figures and tables are counted from the paper's own captions: detections bind to the nearest caption, strays are dropped, a caption without a detection is kept as such and nothing is invented."""
from types import SimpleNamespace

import pymupdf
import pytest

from backend.parsing.captions import find_captions
from backend.parsing.figure_extractor import FigureExtractor
from backend.parsing.table_extractor import TableExtractor
from backend.prereqai_eval import caption_eval, gate

pytestmark = pytest.mark.prereqai


def grid(page, x, y, rows=3, cols=3, w=60, h=18):
    shape = page.new_shape()
    for r in range(rows + 1):
        shape.draw_line((x, y + r * h), (x + cols * w, y + r * h))
    for c in range(cols + 1):
        shape.draw_line((x + c * w, y), (x + c * w, y + rows * h))
    shape.finish(width=0.8)
    shape.commit()
    for r in range(rows):
        for c in range(cols):
            page.insert_text((x + c * w + 4, y + r * h + 13), f"r{r}c{c}", fontsize=9)


def picture(page, rect):
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 80, 60), False)
    pixmap.clear_with(200)
    page.insert_image(rect, pixmap=pixmap)


def build(tmp_path, draw):
    path = tmp_path / "paper.pdf"
    document = pymupdf.open()
    draw(document.new_page())
    document.save(path)
    document.close()
    return str(path)


def run(path):
    holder = SimpleNamespace(tables=[], figures=[])
    TableExtractor().extract(path, holder)
    FigureExtractor().extract(path, holder)
    return holder


def test_a_caption_opens_a_line_but_a_sentence_that_mentions_a_table_does_not(tmp_path):
    def draw(page):
        page.insert_text((72, 100), "As Table 2 shows, results improve.", fontsize=10)
        page.insert_text((72, 140), "Table 1: Results on the benchmark.", fontsize=10)
        page.insert_text((72, 180), "Fig. 3: The model.", fontsize=10)
        page.insert_text((72, 220), "Figure 4 shows the loss.", fontsize=10)

    found = {(c["kind"], c["label"]) for c in find_captions(build(tmp_path, draw))}
    assert found == {("table", "1"), ("figure", "3")}


def test_a_grid_binds_to_its_caption_and_a_grid_near_no_caption_is_not_a_table(tmp_path):
    def draw(page):
        page.insert_text((72, 80), "Table 1: Accuracy of the method.", fontsize=10)
        grid(page, 72, 95)
        grid(page, 72, 600)  # a box far from any caption

    held = run(build(tmp_path, draw))
    assert [(t.label, t.detected) for t in held.tables] == [("1", True)] and held.tables[0].rows[0][0] == "r0c0" and held.tables[0].caption.startswith("Table 1: Accuracy")


def test_a_caption_with_no_grid_is_kept_without_invented_rows(tmp_path):
    def draw(page):
        page.insert_text((72, 100), "Table 2: A table without ruling lines.", fontsize=10)
        page.insert_text((72, 130), "model   score", fontsize=10)

    held = run(build(tmp_path, draw))
    assert len(held.tables) == 1 and held.tables[0].label == "2" and held.tables[0].detected is False and held.tables[0].rows == []


def test_two_grids_under_one_caption_are_one_table(tmp_path):
    def draw(page):
        page.insert_text((72, 80), "Table 5: A table split by a gap.", fontsize=10)
        grid(page, 72, 95, rows=2)
        grid(page, 72, 160, rows=2)

    held = run(build(tmp_path, draw))
    assert len(held.tables) == 1 and len(held.tables[0].rows) == 4


def test_sub_pictures_under_one_figure_caption_are_one_figure_and_a_stray_picture_is_not_a_figure(tmp_path):
    def draw(page):
        picture(page, pymupdf.Rect(72, 100, 152, 160))
        picture(page, pymupdf.Rect(170, 100, 250, 160))
        page.insert_text((72, 180), "Figure 1: Two panels of one figure.", fontsize=10)
        picture(page, pymupdf.Rect(72, 650, 152, 710))  # a logo far from every caption

    held = run(build(tmp_path, draw))
    assert [(f.label, f.detected_by) for f in held.figures] == [("1", "image")]


def test_a_figure_caption_with_nothing_near_it_is_caption_only_and_a_paper_without_captions_keeps_raw_detections(tmp_path):
    def only_caption(page):
        page.insert_text((72, 300), "Figure 7: A figure whose picture is missing.", fontsize=10)

    held = run(build(tmp_path, only_caption))
    assert [(f.label, f.detected_by, f.width) for f in held.figures] == [("7", "caption_only", 0)]

    def no_captions(page):
        picture(page, pymupdf.Rect(72, 100, 152, 160))
        grid(page, 72, 300)

    raw = run(build(tmp_path, no_captions))
    assert len(raw.figures) == 1 and raw.figures[0].label == "" and len(raw.tables) == 1 and raw.tables[0].label == ""


def test_the_shipped_papers_agree_with_their_own_captions_and_the_gate_records_the_weak_table_rows():
    report = caption_eval.evaluate()
    assert report["label_agreement"] >= 0.97 and report["phantom_free"] == 1.0 and set(report["papers"]) == {"chain-of-thought", "dpo", "mixtral", "constitutional-ai", "gqa", "mistral-7b"}
    assert report["papers"]["mistral-7b"]["reference"] == 11 and report["papers"]["mistral-7b"]["missed"] == []  # Mistral 7B has 5 table and 6 figure captions; the extractors used to report 0 tables
    assert 0.9 <= report["table_rows"] < 1.0  # 0.196 before ruling-less grids (geometry_tables.py), 0.608 before labelled-record boxes (record_tables.py); real-paper rows have no reference, and some tables stay unfound
    checks = []
    gate.caption_checks(checks, gate.load_thresholds()["captions"])
    assert {c["metric"] for c in checks} == {"label_agreement", "phantom_free", "figure_located", "table_rows", "grid_table_rows", "prose_sample_rows", "cell_provenance", "real_cell_recall", "real_cell_precision"} and all(c["passed"] for c in checks)


def test_a_degraded_extraction_fails_the_gate(monkeypatch):
    monkeypatch.setattr(caption_eval, "evaluate", lambda paths=None: {"papers": {"x": {"missed": [("table", "1")], "phantom": 1}}, "label_agreement": 0.5, "phantom_free": 0.8, "figure_located": 0.1, "table_rows": 0.0, "grid_table_rows": 0.0,
                                                                        "prose_sample_rows": 0.0, "prose_sample_with_rows": 0, "prose_sample_captions": 12})
    checks = []
    gate.caption_checks(checks, gate.load_thresholds()["captions"])
    mocked = [c for c in checks if not c["metric"].startswith("real_cell")]  # the real-cell checks read the PDF itself, not the mocked report
    assert not any(c["passed"] for c in mocked) and "missed" in checks[0]["detail"]


def test_mixtral_table_3_is_extracted_with_two_line_row_labels_merged_and_prose_boxes_are_read_as_labelled_records():
    from types import SimpleNamespace

    from backend.parsing.table_extractor import TableExtractor

    holder = SimpleNamespace(tables=[], figures=[])
    TableExtractor().extract(str(caption_eval.HERE / "benchmark" / "pdfs" / "mixtral.pdf"), holder)  # type: ignore[arg-type]
    table = next(t for t in holder.tables if t.label == "3")
    assert table.detected and len(table.rows) == 8
    assert table.rows[1] == ["MMLU (MCQ in 57 subjects)", "69.9%", "70.0%", "70.6%"] and table.rows[-1] == ["MT Bench (for Instruct Models)", "6.86", "8.32", "8.30"]
    report = caption_eval.evaluate()
    assert report["cell_violations"] == 0 and report["grid_table_rows"] >= 0.79
    assert report["prose_sample_with_rows"] == report["record_tables"] == 17 and report["sets"]["heldout"]["prose_sample_with_rows"] == 0  # example boxes are read as [label, passage] rows of the page's own words (record_tables.py), with 0 cell violations; none on the held-out PDFs
    assert report["grid_captions"] + report["prose_sample_captions"] == report["table_captions"]
    cot = next(p for p in caption_eval.pdfs() if p.stem == "chain-of-thought")
    assert caption_eval.independent_table_kinds(cot)["13"] == "prose_sample" and caption_eval.independent_table_kinds(caption_eval.HERE / "benchmark" / "pdfs" / "mixtral.pdf")["3"] == "grid"
    box = next(t for t in TableExtractor().extract(str(cot), SimpleNamespace(tables=[], figures=[])).tables if t.label == "13")  # type: ignore[arg-type]
    assert [row[0] for row in box.rows] == ["QUESTION:", "MODEL ANSWER (CORRECT):", "QUESTION:", "MODEL ANSWER (INCORRECT):"] and box.rows[0][1].startswith("Take the last letters of the words in")
