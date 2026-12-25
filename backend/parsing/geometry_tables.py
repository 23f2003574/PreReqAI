from typing import Any
import re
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
WINDOW_MARGIN = 12.0  # points added on each side of a narrow caption when the table is searched for inside its horizontal extent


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


def _text_runs_across(words, middle):
    """Whether some line holds two neighbouring words, one before the centre and one after, closer than a cell gap: running text crosses the centre (one-column prose), which a single word spanning it need not."""
    for line in _lines(words):
        for left, right in zip(line, line[1:]):
            if left[2] <= middle <= right[0] and right[0] - left[2] < CELL_GAP:
                return True
    return False


def _column_words(words, caption_bbox, page_width):
    """The words in the caption's text column. A page is two-column when words sit on both sides of the centre and none crosses it (prose in one column crosses it on almost every line); the caption's column is then its half. A caption
    spanning 60% of the page or more, or a one-column page, uses every word."""
    middle = page_width / 2
    crossing = any(w[0] < middle - 6.0 and w[2] > middle + 6.0 for w in words) or _text_runs_across(words, middle)
    both = any(w[2] < middle for w in words) and any(w[0] > middle for w in words)
    if crossing or not both or caption_bbox[2] - caption_bbox[0] >= 0.6 * page_width:
        return list(words)
    return [w for w in words if ((w[0] + w[2]) / 2 < middle) == (caption_bbox[0] < middle)]


MAX_HEADER_LINES = 3  # a header may be spread over this many single-cell lines ("Benchmark", "MT Bench", "(5-shot)") before the row of cells it belongs to


def _header_ahead(lines, index):
    """Whether the single-cell line at `index` is followed, within MAX_HEADER_LINES short single-cell lines, by a line of at least two cells: it is then part of the table's header, not the prose around it."""
    for later in lines[index + 1:index + 1 + MAX_HEADER_LINES]:
        cells = _cells(later)
        if len(cells) >= 2:
            return True
        if cells[0][1] - cells[0][0] >= 160:
            return False
    return False


PROSE_WORDS = 7  # a cell of this many words or more is a sentence, not a table cell


def _prose_rows(run):
    """How many lines of `run` hold a sentence-long cell."""
    return sum(1 for cells in run if any(len(cell[2].split()) >= PROSE_WORDS for cell in cells))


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
        elif cells[0][1] - cells[0][0] < 160 and _header_ahead(lines, index) and (run or _stacked_label(cells)):
            run.append(cells)  # a short sub-heading row inside the table, or one line of a header spread over several lines
        elif run and _dense_row(cells) and index + 1 < len(lines) and len(_cells(lines[index + 1])) >= 2:
            run.append(cells)  # a row set so tightly that it is one cell ("(text-davinci-002) Chain of thought 46.9 (+31.3) 68.9 ..."), between two rows of the table (25 Dec 2026)
        else:
            break
        previous = (top, bottom)
    while run and len(run[-1]) < 2 and not upward:
        run.pop()
    return run


DENSE_FIGURES = 2  # a single-cell line with this many stand-alone figures inside a table is a tightly set row, not prose


def _dense_row(cells):
    """Whether the single cell of a line is a table row whose cells were set closer than CELL_GAP: it holds DENSE_FIGURES or more stand-alone figures (a sentence quotes a number now and then;
    a row is mostly figures)."""
    words = cells[0][2].split()
    figures = [w for w in words if re.fullmatch(r"\(?[-+−–]?\d+(?:\.\d+)?%?\)?", w)]
    return len(cells) == 1 and len(figures) >= DENSE_FIGURES and len(figures) * 2 >= len(words) - 1


STACK_OFFSET = 7.0  # points: a label line whose centre lies this close to a row of cells is one line of that row's label, set above or below the numbers (two-line row labels centred on the row)


def _stacked_label(cells):
    """Whether the single cell is a short row-label fragment (not a sentence)."""
    return len(cells) == 1 and len(cells[0][2].split()) < PROSE_WORDS


def _stack_labels(run):
    """Top-to-bottom lines with every single-cell label fragment centred within STACK_OFFSET of a multi-cell line (and left of that line's first cell) moved into a new leading label cell of that line, fragments in reading order.
    Other single-cell lines (sub-headings, header lines) stay as they were."""
    centre = lambda cells: (min(c[3] for c in cells) + max(c[4] for c in cells)) / 2  # noqa: E731
    wide = [i for i, cells in enumerate(run) if len(cells) >= 2]
    owner: dict[int, int] = {}
    for i, cells in enumerate(run):
        if len(cells) != 1 or not wide:
            continue
        near = min(wide, key=lambda j: abs(centre(run[j]) - centre(cells)))
        gap = abs(centre(run[near]) - centre(cells))
        if 0.5 < gap <= STACK_OFFSET and cells[0][1] <= run[near][0][0] + 1.0:
            owner[i] = near
    if not owner:
        return run
    out = []
    for i, cells in enumerate(run):
        if i in owner:
            continue
        parts = sorted(((centre(run[k]), run[k][0]) for k, j in owner.items() if j == i), key=lambda t: t[0])
        if parts:
            frags = [p[1] for p in parts]
            cells = [(min(f[0] for f in frags), max(f[1] for f in frags), " ".join(f[2] for f in frags), min(f[3] for f in frags), max(f[4] for f in frags)), *cells]
        out.append(cells)
    return out


def _columns(run):
    """Column intervals from the lines that have the most common cell count; every other line is fitted to them."""
    counts = [len(cells) for cells in run if len(cells) >= 2]
    modal = max(set(counts), key=lambda n: (counts.count(n), n))
    models = [cells for cells in run if len(cells) == modal]
    return [(min(m[i][0] for m in models), max(m[i][1] for m in models)) for i in range(modal)]


MIN_GUTTER = 3.5  # points: a vertical strip this wide that no word of the table touches is a column boundary even when it is narrower than CELL_GAP (tightly set numeric columns)


def _modal(lines):
    counts = [len(c) for c in lines if len(c) >= 2]
    return max(counts, key=lambda n: (counts.count(n), n)) if counts else 0


def _gutter_refine(run, words):
    """`run` with its lines re-split at every gutter of the table (an x-interval free of words in every line), when that yields more columns than the wide-gap split; else `run` unchanged. Row labels keep their
    word spaces (a space is narrower than a gutter), and only separations that run through the whole table are used, so a gap inside one line alone never splits a cell."""
    boxes = []
    for cells in run:
        top, bottom = min(c[3] for c in cells), max(c[4] for c in cells)
        left, right = min(c[0] for c in cells), max(c[1] for c in cells)
        boxes.append(sorted((w for w in words if left - 0.5 <= w[0] and w[2] <= right + 0.5 and top - 1 <= w[1] and w[3] <= bottom + 1), key=lambda w: w[0]))
    spans = sorted((w[0], w[2]) for line in boxes for w in line)
    merged: list[list[float]] = []
    for x0, x1 in spans:
        if merged and x0 <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], x1)
        else:
            merged.append([x0, x1])
    cuts = [(a[1] + b[0]) / 2 for a, b in zip(merged, merged[1:]) if b[0] - a[1] >= MIN_GUTTER]
    refined = []
    for line in boxes:
        made: list[Any] = []
        last = None
        for w in line:
            index = sum(1 for cut in cuts if cut < w[0])
            if made and index == last:
                x0, _, text, y0, y1 = made[-1]
                made[-1] = (x0, w[2], f"{text} {w[4]}", min(y0, w[1]), max(y1, w[3]))
            else:
                made.append((w[0], w[2], w[4], w[1], w[3]))
            last = index
        refined.append(made)
    if not refined or any(not cells for cells in refined):
        return run
    return refined if _modal(refined) > _modal(run) else run


def _split_spanning(run, columns, words):
    """`run` with each cell that runs over several columns split at them, when every word of the cell lies inside one column and the words fall in at least two (24 Dec 2026): tightly set
    figures ("83.6% 83.1% 59.7% 30.6%") and their headers ("MMLU HellaS WinoG PIQA") sit closer than CELL_GAP, so a line was one cell where the table's other lines have four. A cell
    whose words straddle a column boundary (a header centred over two columns, a long row label) is kept whole."""
    def column_of(word):
        width = max(word[2] - word[0], 1e-6)
        best = max(range(len(columns)), key=lambda i: max(0.0, min(word[2], columns[i][1]) - max(word[0], columns[i][0])))
        inside = max(0.0, min(word[2], columns[best][1]) - max(word[0], columns[best][0]))
        return best if inside >= 0.5 * width else None

    out = []
    for cells in run:
        made: list[Any] = []
        for cell in cells:
            x0, x1, _, y0, y1 = cell
            inner = sorted((w for w in words if x0 - 0.5 <= w[0] and w[2] <= x1 + 0.5 and y0 - 1 <= w[1] and w[3] <= y1 + 1), key=lambda w: w[0])
            placed = [column_of(w) for w in inner]
            if len(inner) < 2 or None in placed or 0 in placed or len(set(placed)) < 2 or placed != sorted(placed):  # the label column is never split off a value
                made.append(cell)
                continue
            groups: list[Any] = []
            for word, index in zip(inner, placed):
                if groups and groups[-1][0] == index:
                    _, (gx0, _, text, gy0, gy1) = groups[-1]
                    groups[-1] = (index, (gx0, word[2], f"{text} {word[4]}", min(gy0, word[1]), max(gy1, word[3])))
                else:
                    groups.append((index, (word[0], word[2], word[4], word[1], word[3])))
            if not all(" " not in text or re.search(r"\d", text) for _, (_, _, text, _, _) in groups):  # a part of several words without a figure ("Prior best N/A", "Chain of") is a label
                made.append(cell)  # that wraps or a phrase, not a cell of its own: kept whole as before
                continue
            made.extend(group for _, group in groups)
        out.append(made)
    return out


def _dense_fit(cells, columns):
    """The row of a tightly set single-cell line: its leading words are the label, then one figure (with any "(+0.3)" change after it) per value column, when the figures fill
    exactly the columns after the first; else None (the line is fitted like any other)."""
    if not _dense_row(cells):
        return None
    words, label, values = cells[0][2].split(), [], []  # type: ignore[var-annotated]
    for word in words:
        if re.fullmatch(r"\(?[-+−–]?\d+(?:\.\d+)?%?\)?", word) and not (word.startswith("(") and values):
            values.append(word)
        elif values and word.startswith("("):
            values[-1] += " " + word
        elif values:
            return None  # a word after the figures: not a plain row
        else:
            label.append(word)
    return [" ".join(label), *values] if label and len(values) == len(columns) - 1 else None


def _fit(cells, columns):
    dense = _dense_fit(cells, columns) if len(cells) == 1 else None
    if dense:
        return dense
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
    attempts = [column]
    if caption_bbox[2] - caption_bbox[0] < 0.6 * page_width:  # a narrow caption: the table may sit beside prose (half-width table, text wrapped around it) and is looked for again inside the caption's own horizontal extent
        attempts.append([w for w in column if w[0] >= caption_bbox[0] - WINDOW_MARGIN and w[2] <= caption_bbox[2] + WINDOW_MARGIN])
    for words_in in attempts:
        below = _lines([w for w in words_in if (w[1] + w[3]) / 2 > bottom])
        above = list(reversed(_lines([w for w in words_in if (w[1] + w[3]) / 2 < top])))
        for lines, upward in ((below, False), (above, True)):
            run = _run(lines, upward)
            if _prose_rows(run) * 2 > len(run):  # most lines carry a sentence-long cell: prose beside a table, not a table
                continue
            if len([cells for cells in run if len(cells) >= 2]) >= MIN_ROWS:
                if upward:
                    run.reverse()
                run = _stack_labels(run)
                run = _gutter_refine(run, words_in)
                columns = _columns(run)
                run = _split_spanning(run, columns, words_in)
                rows = [_fit(cells, columns) for cells in run]
                provenance = [{"bbox": (min(c[0] for c in cells), min(c[3] for c in cells), max(c[1] for c in cells), max(c[4] for c in cells))} for cells in run]
                return _flag_duplicates(rows, provenance)
    return None


def _flag_duplicates(rows, provenance):
    """(rows, provenance) where a row identical to an earlier one carries `duplicate_of` (that earlier row's index) in its provenance. Duplicate rows are real in many tables (repeated runs), so none is dropped; the flag lets a reader
    or a consumer decide. A row seen twice at the SAME position (one set of words read twice) is not a table row at all and cannot occur here, because every row comes from its own line."""
    first: dict = {}
    flagged = []
    for index, (row, where) in enumerate(zip(rows, provenance)):
        key = tuple(row)
        flagged.append({**where, "duplicate_of": first[key]} if key in first else dict(where))
        first.setdefault(key, index)
    return rows, flagged


def integrity_violations(rows, provenance, words_by_page):
    """The declared cell-provenance invariants of one extracted table, as messages (empty when it holds): every row has a provenance entry with a box and a page; every row has the same number of columns; every word of every
    cell is one of the extracted words of the cited page (`words_by_page` {page: [(x0, y0, x1, y1, text)]}), inside the row's box. Nothing is inferred: a table that breaks one is dropped by the caller, never repaired."""
    found = []
    if len(provenance) != len(rows):
        return [f"provenance has {len(provenance)} entries for {len(rows)} rows"]
    width = len(rows[0]) if rows else 0
    for number, (row, where) in enumerate(zip(rows, provenance)):
        if len(row) != width:
            found.append(f"row {number} has {len(row)} columns, not {width}")
        page, box = where.get("page", 1), where.get("bbox")
        if not box or len(box) != 4:
            found.append(f"row {number} has no bounding box")
            continue
        available = [w[4] for w in words_by_page.get(page, ()) if box[0] - 1 <= w[0] and w[2] <= box[2] + 1 and box[1] - 1 <= w[1] and w[3] <= box[3] + 1]
        for cell in row:
            for token in cell.split():
                if token in available:
                    available.remove(token)
                else:
                    found.append(f"cell not on the cited page: {token!r} in row {number}")
    return found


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
                result = record_tables.records_near(words, caption["bbox"], page.rect.width)  # an example box of labelled passages, which the grid reading rightly refuses
            if result is None:
                continue
            rows, provenance = result
            # a table that ends near the bottom of its page continues on the next page if that page opens with the same number of columns
            last = provenance[-1]["bbox"]
            if provenance[-1].get("layout") != "labelled_records" and page.rect.height - last[3] <= PAGE_END and caption["page"] < document.page_count:
                following = document[caption["page"]]
                later = [(w[0], w[1], w[2], w[3], w[4]) for w in following.get_text("words")]
                if not any(c["page"] == caption["page"] + 1 and c["kind"] == "table" and c["bbox"][1] < PAGE_START + 40 for c in captions):
                    more = continuation(later, len(rows[0]), following.rect.height, following.rect.width, caption["bbox"])
                    if more:
                        rows, provenance = rows + more[0], provenance + [{**p, "page": caption["page"] + 1} for p in more[1]]
            provenance = [{**p, "page": p.get("page", caption["page"])} for p in provenance]
            words_by_page = {}
            for number in {p["page"] for p in provenance}:
                words_by_page[number] = [(w[0], w[1], w[2], w[3], w[4]) for w in document[number - 1].get_text("words")]
            if integrity_violations(rows, provenance, words_by_page):  # a table whose cells cannot be traced to the page's words is not reported
                continue
            found[index] = (rows, provenance)
    return found


from backend.parsing import record_tables  # noqa: E402  (imported when this module is, so the runtime image's manifest lists it; it uses this module's helpers, defined above)
