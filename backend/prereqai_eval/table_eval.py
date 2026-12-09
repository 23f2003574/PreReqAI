"""Cell-level precision and recall of table extraction on synthetic PDFs whose cell contents are known.

The PDFs are drawn with ReportLab: every cell is a string placed at a chosen x position, so the reference (which text is in which row and column of which table) comes from the fixture definition below and NOT from
the production extractor, its regexes or its word clustering. Cells are compared as (table label, row, column, normalised text). Provenance: the fixtures are written by the maintainers; they show that the extractor
recovers cells of ruling-less tables laid out like these, not that it recovers every table of real papers (see `descriptive_real_papers`, which is reported apart and has no reference)."""
from typing import Any, cast
from pathlib import Path

PAGE_W, PAGE_H = 612.0, 792.0
LEFT = [60.0, 190.0, 320.0, 450.0]  # x positions of four columns on a one-column page
NARROW = [60.0, 120.0, 190.0]  # three columns inside one column of a two-column page

TABLES = {
    "single": {"label": "1", "caption": "Table 1: Accuracy of each model on three benchmarks.", "x": LEFT,
               "rows": [["Model", "MNIST", "CIFAR-10", "ImageNet"], ["Baseline CNN", "98.1", "81.2", "62.0"], ["Residual Net", "99.0", "91.5", "74.3"], ["Vision Transformer", "99.2", "93.1", "77.9"], ["Ours", "99.4", "94.0", "79.6"]]},
    "two_column": {"label": "2", "caption": "Table 2: Ablation of the loss terms.", "x": NARROW,
                   "rows": [["Loss", "Top-1", "Top-5"], ["Cross entropy", "71.2", "90.4"], ["Label smoothing", "72.0", "90.9"], ["Focal", "70.8", "90.1"]]},
    "caption_below": {"label": "3", "caption": "Table 3: Training time in hours.", "x": LEFT[:3],
                      "rows": [["Setting", "GPUs", "Hours"], ["Small", "1", "4.5"], ["Medium", "4", "9.0"], ["Large", "8", "21.5"]]},
    "continued": {"label": "4", "caption": "Table 4: Per-class results.", "x": LEFT,
                  "rows": [["Class", "Precision", "Recall", "F1"], *[[f"Class {n}", f"0.{70 + n}", f"0.{60 + n}", f"0.{65 + n}"] for n in range(1, 17)]]},
}


def _draw(canvas, rows, xs, y):
    for row in rows:
        for x, text in zip(xs, row, strict=False):
            if text:
                canvas.drawString(x, y, text)
        y -= 16


def _body(canvas, x, y, lines):
    for line in lines:
        canvas.drawString(x, y, line)
        y -= 12
    return y


PROSE = ["We study how well deep networks transfer to new tasks and report all of the", "results below. The experiments follow the protocol of the original benchmark and use", "the same optimiser for every model that we compare in this paper."]


COLUMN_PROSE = ["We study how well deep networks", "transfer to new tasks and report", "all of the results below. The", "experiments follow the protocol", "of the original benchmark and", "use the same optimiser for all."]


def build(directory):
    """{fixture name: (path, [(label, rows)])}: the PDFs written into `directory` and the reference rows of every table in each."""
    try:  # a development-only dependency (requirements-dev.txt): the production extractor never needs it
        from reportlab.pdfgen import canvas as rl
    except ImportError as error:
        raise RuntimeError("the synthetic table evaluation needs reportlab (pip install -r requirements-dev.txt)") from error

    out = Path(directory)
    out.mkdir(parents=True, exist_ok=True)
    made = {}

    def start(name):
        path = out / f"{name}.pdf"
        c = rl.Canvas(str(path), pagesize=(PAGE_W, PAGE_H), invariant=1)
        c.setFont("Helvetica", 9)
        return path, c

    path, c = start("single")
    y = _body(c, 60, 720, PROSE) - 14
    c.drawString(60, y, TABLES["single"]["caption"])
    _draw(c, TABLES["single"]["rows"], TABLES["single"]["x"], y - 22)
    _body(c, 60, y - 140, PROSE)
    c.save()
    made["single"] = (path, [("1", TABLES["single"]["rows"])])

    path, c = start("two_column")
    _body(c, 320, 720, COLUMN_PROSE * 3)
    _body(c, 60, 720, COLUMN_PROSE)
    c.drawString(60, 660, TABLES["two_column"]["caption"][:34])
    c.drawString(60, 649, TABLES["two_column"]["caption"][34:])
    _draw(c, TABLES["two_column"]["rows"], [60.0, 150.0, 210.0], 626)
    _body(c, 60, 540, COLUMN_PROSE)
    c.save()
    made["two_column"] = (path, [("2", TABLES["two_column"]["rows"])])

    path, c = start("caption_below")
    _body(c, 60, 720, PROSE)
    _draw(c, TABLES["caption_below"]["rows"], TABLES["caption_below"]["x"], 650)
    c.drawString(60, 650 - 16 * 4 - 6, TABLES["caption_below"]["caption"])
    _body(c, 60, 520, PROSE)
    c.save()
    made["caption_below"] = (path, [("3", TABLES["caption_below"]["rows"])])

    path, c = start("continued")
    rows = TABLES["continued"]["rows"]
    _body(c, 60, 720, PROSE)
    c.drawString(60, 200, TABLES["continued"]["caption"])
    first = 200 - 16
    on_page_one = int((first - 40) // 16) + 1
    _draw(c, rows[:on_page_one], LEFT, first)
    c.showPage()
    c.setFont("Helvetica", 9)
    _draw(c, rows[on_page_one:], LEFT, PAGE_H - 50)
    _body(c, 60, PAGE_H - 50 - 16 * (len(rows) - on_page_one) - 20, PROSE)
    c.save()
    made["continued"] = (path, [("4", rows)])

    path, c = start("prose_only")
    _body(c, 60, 720, PROSE + ["Table 2 The accuracy reported above is the mean of five runs of each experiment.", "Figure 3 and Table 5 are discussed in the next section of this paper in full detail."] + PROSE)
    c.save()
    made["prose_only"] = (path, [])

    path, c = start("empty")
    _body(c, 60, 720, PROSE)
    c.drawString(60, 640, "Table 6: A table whose contents were lost.")
    _body(c, 60, 560, PROSE)
    c.save()
    made["empty"] = (path, [])

    path, c = start("ragged")
    rows = [["Method", "Score", "Notes"], ["Alpha", "0.91", ""], ["Beta", "0.88", "tuned"], ["Gamma", "", "n/a"]]
    c.drawString(60, 700, "Table 7: Methods with missing entries.")
    _draw(c, rows, [60.0, 190.0, 320.0], 676)
    _body(c, 60, 560, PROSE)
    c.save()
    made["ragged"] = (path, [("7", rows)])
    return made


def _norm(text):
    return " ".join(str(text).split()).lower()


def cells(tables):
    """{(label, row, column, text)} of non-empty cells."""
    return {(str(label), r, c, _norm(text)) for label, rows in tables for r, row in enumerate(rows) for c, text in enumerate(row) if _norm(text)}


def evaluate(directory):
    """{per fixture: precision, recall, f1, phantom_tables; overall: pooled cell precision, recall and F1, phantom_tables: tables extracted for a caption that has none or no real table}."""
    from types import SimpleNamespace

    from backend.parsing.table_extractor import TableExtractor

    per, hit, got, want, phantom = {}, 0, 0, 0, 0
    for name, (path, reference) in build(directory).items():
        holder = SimpleNamespace(tables=[])
        TableExtractor().extract(str(path), cast("Any", holder))
        extracted = cells([(t.label, t.rows) for t in holder.tables if t.rows])
        truth = cells(reference)
        right = len(extracted & truth)
        labels = {label for label, _ in reference}
        fake = sum(1 for t in holder.tables if t.rows and t.label not in labels)
        per[name] = {"precision": right / len(extracted) if extracted else 1.0, "recall": right / len(truth) if truth else 1.0, "phantom_tables": fake}
        hit, got, want, phantom = hit + right, got + len(extracted), want + len(truth), phantom + fake
    precision, recall = (hit / got if got else 1.0), (hit / want if want else 1.0)
    return {"fixtures": per, "precision": precision, "recall": recall, "f1": (2 * precision * recall / (precision + recall)) if precision + recall else 0.0, "phantom_tables": phantom}


def descriptive_real_papers():
    """Descriptive only, no reference: tables with rows / table captions on the shipped PDFs (see caption_eval)."""
    from . import caption_eval

    report = caption_eval.evaluate()
    return {"table_rows_share": report["table_rows"], "papers": {n: (p["tables_with_rows"], p["table_captions"]) for n, p in report["papers"].items()}}


def evaluate_real():
    """Cell precision and recall on the hand-transcribed tables of `fixtures/real_table_cells.json` (a real paper's PDF); cells compared as (table label, row, column, normalised text)."""
    import json
    from types import SimpleNamespace

    from backend.parsing.table_extractor import TableExtractor

    from . import caption_eval

    gold = json.loads((Path(__file__).parent / "fixtures" / "real_table_cells.json").read_text(encoding="utf-8"))
    pdf = next(p for p in caption_eval.pdfs() if p.stem == gold["paper"])
    holder = SimpleNamespace(tables=[])
    TableExtractor().extract(str(pdf), cast("Any", holder))
    truth = cells([(label, rows) for label, rows in gold["tables"].items()])
    extracted = cells([(t.label, t.rows) for t in holder.tables if t.rows and t.label in gold["tables"]])
    right = len(extracted & truth)
    return {"precision": right / len(extracted) if extracted else 0.0, "recall": right / len(truth), "cells": len(truth), "tables": len(gold["tables"])}
