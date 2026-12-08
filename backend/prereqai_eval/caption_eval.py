"""Caption-to-object agreement of the figure and table extraction on the six PDFs shipped with the repository (three benchmark papers, three held-out papers).

The paper's own captions are the reference for how many figures and tables it has. They are found here a second, independent way (every text line of the page text that opens with `Table N` / `Figure N` / `Fig. N` and a
separator) and compared with what the extractors return (which find captions through text blocks and bind detected pictures, drawings and ruled grids to them). Reported per paper and pooled:
* label_agreement: share of the union of caption labels that both methods found (a label the extractors invented, or one they missed, lowers it);
* phantom_free: share of extracted objects that carry a label the independent method also found (an object with no caption behind it counts against it);
* figure_located: share of figure captions whose picture or drawing was found (the rest are kept as caption-only figures, never given an invented picture);
* table_rows: share of table captions for which a ruled grid with rows was found. Most ML-paper tables have no ruling lines; their rows are NOT extracted (detected=False), and this number says how often.
Provenance: no labels are written by anyone: the references are the PDFs' own text, so this is a structural check, not human validation, and the PDFs are three tuned-on and three held-out papers of one field."""
from typing import Any, cast
import re
from pathlib import Path
from types import SimpleNamespace

import pymupdf

HERE = Path(__file__).resolve().parent
LINE = re.compile(r"^(Table|Figure|Fig\.?)\s+((?:[A-Z]\.)?\d{1,3})\s*(?:[:.–—\-]|$)")


def pdfs():
    return sorted([*(HERE / "benchmark" / "pdfs").glob("*.pdf"), *(HERE / "heldout" / "pdfs").glob("*.pdf")])


def independent_labels(path):
    """{(kind, label)} from the plain text lines of every page."""
    found = set()
    with pymupdf.open(path) as document:
        for page in document:
            for line in page.get_text().split("\n"):
                match = LINE.match(line.strip())
                if match:
                    found.add(("table" if match.group(1) == "Table" else "figure", match.group(2)))
    return found


def _integrity(path, tables):
    """(tables with row provenance, violations of the declared cell-provenance invariants over them): every cell word is one of the cited page's words inside the row's box, every row has the same number of columns and a box
    (backend/parsing/geometry_tables.integrity_violations). The check reads the PDF's own words, not the extractor's regexes or clustering."""
    from backend.parsing import geometry_tables

    checked = violations = 0
    with pymupdf.open(path) as document:
        for table in tables:
            provenance = getattr(table, "row_provenance", None)
            if not table.rows or not provenance:
                continue
            checked += 1
            pages = {p.get("page", table.page_number) for p in provenance}
            words = {n: [(w[0], w[1], w[2], w[3], w[4]) for w in document[n - 1].get_text("words")] for n in pages if 1 <= n <= document.page_count}
            violations += len(geometry_tables.integrity_violations(table.rows, [{**p, "page": p.get("page", table.page_number)} for p in provenance], words))
    return checked, violations


def evaluate(paths=None):
    from backend.parsing.figure_extractor import FigureExtractor
    from backend.parsing.table_extractor import TableExtractor

    rows = {}
    for path in paths or pdfs():
        holder = SimpleNamespace(tables=[], figures=[])
        TableExtractor().extract(str(path), cast("Any", holder))
        FigureExtractor().extract(str(path), cast("Any", holder))
        checked, violations = _integrity(path, holder.tables)
        reference = independent_labels(path)
        tables = {("table", t.label) for t in holder.tables if t.label}
        figures = {("figure", f.label) for f in holder.figures if f.label}
        ours = tables | figures
        captioned = {k for k in reference}
        rows[Path(path).stem] = {
            "reference": len(reference), "extracted": len(ours), "agree": len(ours & reference), "union": len(ours | reference),
            "objects": len(holder.tables) + len(holder.figures), "labelled_objects": len(ours), "phantom": len(ours - reference), "missed": sorted(reference - ours),
            "tables_checked": checked, "cell_violations": violations, "table_captions": sum(k == "table" for k, _ in captioned), "tables_with_rows": sum(1 for t in holder.tables if t.label and t.detected),
            "figure_captions": sum(k == "figure" for k, _ in captioned), "figures_located": sum(1 for f in holder.figures if f.label and f.detected_by != "caption_only"),
        }
    total = {key: sum(r[key] for r in rows.values()) for key in next(iter(rows.values()))if key != "missed"} if rows else {}
    share = lambda a, b: (total[a] / total[b]) if total.get(b) else 1.0  # noqa: E731
    return {"papers": rows, "label_agreement": share("agree", "union"), "phantom_free": 1.0 - share("phantom", "labelled_objects") if total.get("labelled_objects") else 1.0,
            "figure_located": share("figures_located", "figure_captions"), "table_rows": share("tables_with_rows", "table_captions"),
            "tables_checked": total.get("tables_checked", 0), "cell_violations": total.get("cell_violations", 0), "table_captions": total.get("table_captions", 0), "tables_with_rows": total.get("tables_with_rows", 0)}
