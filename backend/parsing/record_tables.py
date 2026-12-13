"""Rows of labelled-record tables: captioned tables whose rows are a label and a passage of text, drawn without ruling lines.

Many ML-paper tables are not grids of numbers but example boxes: "QUESTION: ... / MODEL ANSWER (CORRECT): ..." (labels set inline, in capitals, ending with a colon) or "Prompt | ...", "DPO | ...", "Judgment | ..." (a short
label in a left gutter, the passage to its right). The grid detector (geometry_tables) rightly refuses them, because their cells are sentences. Here such a table is read as rows of two cells, [label, passage], each cell made only of the
page's own words, with the row's box, so the cell-provenance invariants (geometry_tables.integrity_violations) hold by construction and are checked again by the caller.

Only a table the paper CAPTIONS is searched for, on the side of its caption that is nearer (below, else above), within the caption's text column, over lines no more than MAX_GAP apart (MAX_FIRST_GAP from the caption). Every
line of that run must belong to a record that opens with a label: one unlabelled line ends the run, and fewer than MIN_RECORDS records is no table. Nothing is invented or reworded; a passage keeps its words in reading order.
The thresholds were set on the three benchmark PDFs only; the held-out three are reported apart (caption_eval.evaluate)."""
import re

from backend.parsing.geometry_tables import CELL_GAP, _column_words, _flag_duplicates, _lines

MAX_GAP = 13.0  # points between consecutive lines of one table (records are about 6 points apart, a following paragraph about 18)
MAX_FIRST_GAP = 24.0  # points between the caption and the table's first or last line
MIN_RECORDS = 2
MAX_LABEL_WORDS = 8  # an inline label ("MODEL ANSWER (INCORRECT; CALCULATOR ERROR ONLY):") has at most this many words
MAX_GUTTER_WORDS = 3  # a gutter label ("Prompt", "DPO", "Judgment") has at most this many words ...
GUTTER_GAP = 15.0  # ... and this much white space between it and its passage
ALIGN = 3.0  # points: words this close in x start at the same column
_CAPTION = re.compile(r"^(Table|Figure|Fig\.?)\s+(?:[A-Z]\.)?\d{1,3}\s*[:.]")


def _inline_label(line):
    """The number of words of an inline capitals label that opens `line` (the last of them ends with ':'), or 0."""
    for count, word in enumerate(line[:MAX_LABEL_WORDS], 1):
        text = word[4]
        if any(ch.islower() for ch in text) or not any(ch.isupper() for ch in text):
            return 0
        if text.endswith(":"):
            return count if count < len(line) else 0  # a label alone on its line, with no passage, is a heading, not a record
    return 0


def _gutter_label(line, left, indent=None):
    """The number of words of a short label in the left gutter that opens `line`, or 0: it starts at the run's left edge and its passage starts after a gap of at least GUTTER_GAP, or, once an earlier record has set the
    passage column (`indent`), after a cell gap at that column (a long label such as "Judgment" leaves a narrower gap)."""
    if abs(line[0][0] - left) > ALIGN:
        return 0
    for count in range(1, min(MAX_GUTTER_WORDS, len(line) - 1) + 1):
        gap = line[count][0] - line[count - 1][2]
        if gap >= GUTTER_GAP if indent is None else (gap >= CELL_GAP and abs(line[count][0] - indent) <= 2 * ALIGN):
            return count
    return 0


def _run(lines, upward):
    """The lines that sit next to the caption without a gap larger than MAX_GAP (MAX_FIRST_GAP from the caption), nearest first; stops at another caption."""
    run, previous = [], None
    for line in lines:
        top, bottom = min(w[1] for w in line), max(w[3] for w in line)
        if _CAPTION.match(" ".join(w[4] for w in line[:3])):
            break
        if previous is not None and (previous[0] - bottom if upward else top - previous[1]) > MAX_GAP:
            break
        run.append(line)
        previous = (top, bottom)
    return run


def _records(run):
    """[(label words, passage words)] when every line of `run` (reading order) opens a record or continues the one before, else None. A record is either inline-labelled or gutter-labelled, and one table uses one kind."""
    left = min(line[0][0] for line in run)
    for kind in ("inline", "gutter"):
        records: list = []
        indent = None
        for line in run:
            count = _inline_label(line) if kind == "inline" else _gutter_label(line, left, indent)
            if count:
                if kind == "gutter":
                    start = line[count][0]
                    if indent is not None and abs(start - indent) > ALIGN * 4:
                        records = []
                        break
                    indent = start if indent is None else indent
                records.append((list(line[:count]), list(line[count:])))
            elif records and (kind == "inline" or line[0][0] >= (indent or 0) - ALIGN):
                records[-1][1].extend(line)  # the passage goes on over the next line
            else:
                records = []
                break
        if len(records) >= MIN_RECORDS:
            return records
    return None


def _side(words, bbox, upward):
    lines = _lines([w for w in words if ((w[1] + w[3]) / 2 < bbox[1] if upward else (w[1] + w[3]) / 2 > bbox[3])])
    lines = list(reversed(lines)) if upward else lines
    if not lines:
        return None, None
    edge = min(w[1] for w in lines[0]) - bbox[3] if not upward else bbox[1] - max(w[3] for w in lines[0])
    if edge > MAX_FIRST_GAP:
        return None, None
    run = _run(lines, upward)
    if upward:
        run.reverse()
    found = _records(run) if run else None
    return (found, edge) if found else (None, None)


def records_near(words, caption_bbox, page_width):
    """(rows, provenance) of a labelled-record table next to a caption on one page, or None. `words` are (x0, y0, x1, y1, text); rows are [label, passage]; provenance is one {bbox} per row."""
    column = _column_words(words, caption_bbox, page_width)
    below, below_gap = _side(column, caption_bbox, upward=False)
    above, above_gap = _side(column, caption_bbox, upward=True)
    chosen = below if below and (not above or below_gap <= above_gap) else above
    if not chosen:
        return None
    rows, provenance = [], []
    for label, passage in chosen:
        every = label + passage
        rows.append([" ".join(w[4] for w in label), " ".join(w[4] for w in passage)])
        provenance.append({"bbox": (min(w[0] for w in every), min(w[1] for w in every), max(w[2] for w in every), max(w[3] for w in every)), "layout": "labelled_records"})
    return _flag_duplicates(rows, provenance)
