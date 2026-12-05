"""Figure and table captions as evidence of what a paper contains, and the binding of detected regions to them.

A caption (`Table 3: ...`, `Figure 2. ...`, `Fig. 4: ...`) opens a text line of the paper. Counting the pictures embedded in a PDF or the ruled grids pdfplumber finds says little about a paper's figures and tables:
a figure may be one picture or six, a vector drawing has none, a grid of rules may be a table, a box or half a table. The captions are the paper's own list of its objects, so they decide how many there are
(`reconcile`): detections near the same caption merge into one object, a detection near no caption is not an object of the paper, and a caption with no detection is kept as a caption-only object (its rows
or picture were not found: nothing is invented for it). A paper with no caption of that kind keeps the raw detections."""
from typing import Any
import re

import pymupdf

CAPTION = re.compile(r"^\s*(Table|Figure|Fig\.?)\s+((?:[A-Z]\.)?\d{1,3})\s*[:.\u2013\u2014\-]\s*(?=\S|$)")
BARE_CAPTION = re.compile(r"^\s*(Table|Figure|Fig\.?)\s+((?:[A-Z]\.)?\d{1,3})(?:\s+(?=[A-Z])|\s*$)")  # "Figure 1 The model..." or a line holding only "Figure 1": accepted only as the first line of a text block, where a sentence "Figure 1 shows" cannot begin
MAX_GAP = {"table": 90.0, "figure": 200.0}  # points between a detected region and its caption (a float is set just above or below its caption)


def kind_of(word):
    return "table" if word.lower() == "table" else "figure"


def find_captions(pdf_path):
    """[{kind, label, page, bbox, caption}] one per (kind, label), the first occurrence, in paper order. `bbox` is the text block that holds the caption."""
    found, seen = [], set()
    with pymupdf.open(pdf_path) as document:
        for number, page in enumerate(document, start=1):
            for block in page.get_text("blocks"):
                if block[6] != 0:
                    continue
                for position, line in enumerate(block[4].split("\n")):
                    match = CAPTION.match(line) or (BARE_CAPTION.match(line) if position == 0 else None)
                    if not match:
                        continue
                    kind, label = kind_of(match.group(1)), match.group(2)
                    if (kind, label) not in seen:
                        seen.add((kind, label))
                        found.append({"kind": kind, "label": label, "page": number, "bbox": tuple(block[:4]), "caption": " ".join(block[4].split())[:300]})
                    break
    return found


def gap(region, caption_bbox):
    """The vertical distance in points between a region (x0, y0, x1, y1) and a caption block; 0 when they overlap."""
    return max(0.0, caption_bbox[1] - region[3], region[1] - caption_bbox[3])


def bind(detections, captions, kind):
    """{caption index: [detection, ...]} binding every detection (a dict with `page` and `bbox`) to the nearest caption of `kind` on its page within MAX_GAP; detections that bind to none are returned apart."""
    bound: dict[Any, Any] = {}
    unbound = []
    for detection in detections:
        near = [(gap(detection["bbox"], c["bbox"]), index) for index, c in enumerate(captions) if c["kind"] == kind and c["page"] == detection["page"]]
        near = [item for item in near if item[0] <= MAX_GAP[kind]]
        if near:
            bound.setdefault(min(near)[1], []).append(detection)
        else:
            unbound.append(detection)
    return bound, unbound
