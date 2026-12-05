from typing import Any
"""Table rows recovered from word positions, for tables drawn without ruling lines (most ML-paper tables).

Only a table the paper CAPTIONS is searched for, in the region next to its caption (below it, else above it, within the caption's own text column). Words are grouped into lines by vertical position and each line into cells
at wide horizontal gaps; a run of lines with at least two cells each is a table, and its columns are the x-intervals the lines share. Ordinary prose has one cell per line, so a paragraph never becomes a table. A table that
reaches the bottom of a page continues over the next page's tabular lines. Nothing is invented: when no run of tabular lines exists the caller keeps the caption with empty rows."""
LINE_TOLERANCE = 3.0  # points: words whose vertical centres differ by less are on one line
CELL_GAP = 8.0  # points of white space that separate two cells of one line
MAX_ROW_GAP = 26.0  # a larger vertical gap between lines ends the table
MIN_ROWS = 2
PAGE_END = 90.0  # a table whose last line is this close to the page bottom may continue on the next page
PAGE_START = 90.0  # ... and continues on lines this close to the next page's top


def _lines(words):
    """[[word, ...]] sorted top to bottom; a word is (x0, y0, x1, y1, text)."""
    lines: list[Any] = []
    for word in sorted(words, key=lambda w: ((w[1] + w[3]) / 2, w[0])):
        centre = (word[1] + word[3]) / 2
        if lines and abs(lines[-1]["centre"] - centre) <= LINE_TOLERANCE:
            lines[-1]["words"].append(word)
        else:
            lines.append({"centre": centre, "words": [word]})
    return [sorted(line["words"], key=lambda w: w[0]) for line in lines]


def _cells(line):
    """[(x0, x1, text, y0, y1)] the cells of one line: consecutive words closer than CELL_GAP belong together."""
    cells: list[Any] = []
    for word in line:
        if cells and word[0] - cells[-1][1] < CELL_GAP:
            x0, _, text, y0, y1 = cells[-1]
            cells[-1] = (x0, word[2], f"{text} {word[4]}", min(y0, word[1]), max(y1, word[3]))
        else:
            cells.append((word[0], word[2], word[4], word[1], word[3]))
    return cells


def _column_words(words, caption_bbox, page_width):
    """The words in the caption's text column. A page is two-column when words sit on both sides of the centre and none crosses it (prose in one column crosses it on almost every line); the caption's column is then its half. A caption
    spanning 60% of the page or more, or a one-column page, uses every word."""
    middle = page_width / 2
    crossing = any(w[0] < middle - 6.0 and w[2] > middle + 6.0 for w in words)
    both = any(w[2] < middle for w in words) and any(w[0] > middle for w in words)
    if crossing or not both or caption_bbox[2] - caption_bbox[0] >= 0.6 * page_width:
        return list(words)
    return [w for w in words if ((w[0] + w[2]) / 2 < middle) == (caption_bbox[0] < middle)]


def _run(lines, upward):
    """The table lines, as lists of cells, that open the given lines (nearest the caption first)."""
    run, previous = [], None
    for index, line in enumerate(lines):
        cells = _cells(line)
        top, bottom = min(c[3] for c in cells), max(c[4] for c in cells)
        if previous is not None and (previous[0] - bottom if upward else top - previous[1]) > MAX_ROW_GAP:
            break
        if len(cells) >= 2:
            run.append(cells)
        elif run and index + 1 < len(lines) and len(_cells(lines[index + 1])) >= 2 and cells[0][1] - cells[0][0] < 160:
            run.append(cells)  # a short sub-heading row inside the table
        else:
            break
        previous = (top, bottom)
    while run and len(run[-1]) < 2 and not upward:
        run.pop()
    return run


def _columns(run):
    """Column intervals from the lines that have the most common cell count; every other line is fitted to them."""
    counts = [len(cells) for cells in run if len(cells) >= 2]
    modal = max(set(counts), key=lambda n: (counts.count(n), n))
    models = [cells for cells in run if len(cells) == modal]
    return [(min(m[i][0] for m in models), max(m[i][1] for m in models)) for i in range(modal)]


def _fit(cells, columns):
    row = [""] * len(columns)
    for x0, x1, text, _, _ in cells:
        overlaps = [max(0.0, min(x1, c1) - max(x0, c0)) for c0, c1 in columns]
        index = max(range(len(columns)), key=lambda i: (overlaps[i], -abs((columns[i][0] + columns[i][1]) / 2 - (x0 + x1) / 2)))
        row[index] = f"{row[index]} {text}".strip()
    return row


def table_below_or_above(words, caption_bbox, page_width):
    """(rows, provenance) of the table next to a caption on one page, or None. `words` are (x0, y0, x1, y1, text) of the page; provenance is one {bbox} per row."""
    column = _column_words(words, caption_bbox, page_width)
    bottom, top = caption_bbox[3], caption_bbox[1]
    below = _lines([w for w in column if (w[1] + w[3]) / 2 > bottom])
    above = list(reversed(_lines([w for w in column if (w[1] + w[3]) / 2 < top])))
    for lines, upward in ((below, False), (above, True)):
        run = _run(lines, upward)
        if len([cells for cells in run if len(cells) >= 2]) >= MIN_ROWS:
            if upward:
                run.reverse()
            columns = _columns(run)
            rows = [_fit(cells, columns) for cells in run]
            provenance = [{"bbox": (min(c[0] for c in cells), min(c[3] for c in cells), max(c[1] for c in cells), max(c[4] for c in cells))} for cells in run]
            return rows, provenance
    return None


def continuation(words, columns_hint, page_height, page_width, caption_bbox):
    """Rows at the top of a following page that continue a table (same number of columns and no new caption), as (rows, provenance) or None."""
    column = _column_words(words, caption_bbox, page_width)
    run = _run(_lines(column), upward=False)
    run = [cells for cells in run if len(cells) >= 2]
    if not run or min(c[3] for c in run[0]) >= PAGE_START or any(len(cells) != columns_hint for cells in run):
        return None
    columns = _columns(run)
    return [_fit(cells, columns) for cells in run], [{"bbox": (min(c[0] for c in cells), min(c[3] for c in cells), max(c[1] for c in cells), max(c[4] for c in cells))} for cells in run]


def for_captions(pdf_path, captions):
    """{caption index: (rows, provenance)} for the table captions in `captions` ([{page, bbox, ...}]); a caption with no table next to it is absent."""
    import pymupdf

    found = {}
    with pymupdf.open(pdf_path) as document:
        for index, caption in enumerate(captions):
            page = document[caption["page"] - 1]
            words = [(w[0], w[1], w[2], w[3], w[4]) for w in page.get_text("words")]
            other = [c["bbox"] for j, c in enumerate(captions) if j != index and c["page"] == caption["page"]]
            words = [w for w in words if not any(b[0] <= (w[0] + w[2]) / 2 <= b[2] and b[1] <= (w[1] + w[3]) / 2 <= b[3] for b in other)]
            result = table_below_or_above(words, caption["bbox"], page.rect.width)
            if result is None:
                continue
            rows, provenance = result
            # a table that ends near the bottom of its page continues on the next page if that page opens with the same number of columns
            last = provenance[-1]["bbox"]
            if page.rect.height - last[3] <= PAGE_END and caption["page"] < document.page_count:
                following = document[caption["page"]]
                later = [(w[0], w[1], w[2], w[3], w[4]) for w in following.get_text("words")]
                if not any(c["page"] == caption["page"] + 1 and c["kind"] == "table" and c["bbox"][1] < PAGE_START + 40 for c in captions):
                    more = continuation(later, len(rows[0]), following.rect.height, following.rect.width, caption["bbox"])
                    if more:
                        rows, provenance = rows + more[0], provenance + [{**p, "page": caption["page"] + 1} for p in more[1]]
            provenance = [{**p, "page": p.get("page", caption["page"])} for p in provenance]
            found[index] = (rows, provenance)
    return found

