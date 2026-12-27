import re
from typing import Any
import pdfplumber
import pymupdf

from backend.models import Paper, PaperTable
from backend.parsing import geometry_tables


class TableExtractor:
    """
    Extracts tabular data from research papers.

    Each detected table is stored as a structured
    list of rows for downstream analysis.
    """

    def extract(
        self,
        pdf_path: str,
        paper: Paper,
    ) -> Paper:

        tables: list = []

        captions = self._captions(pdf_path)

        drawn_pages = self._pages_with_table_edges(pdf_path, captions)

        table_counter = 1

        # No page draws anything: nothing can be found, so the file is not opened a third time (which
        # parses every page object). Otherwise pdfplumber is told which pages it will be asked about.
        if drawn_pages is not None and not drawn_pages:
            paper.tables = self.reconcile(tables, [], captions, pdf_path)
            return paper

        found = self._tables_of_pages(pdf_path, sorted(drawn_pages) if drawn_pages else None)

        for page_number, table, _ in found:

            tables.append(PaperTable(table_id=table_counter, page_number=page_number, rows=table))

            table_counter += 1

        paper.tables = self.reconcile(tables, found, captions, pdf_path)

        return paper

    @staticmethod
    def _captions(pdf_path):
        from backend.parsing.captions import find_captions

        try:
            return [c for c in find_captions(pdf_path) if c["kind"] == "table"]
        except Exception:  # a caption search that fails leaves the raw detections as they were
            return []

    @staticmethod
    def reconcile(raw, found, captions, pdf_path=None):
        """The tables of the paper, decided by its captions (see backend/parsing/captions.py): grids bound to one caption merge (a table split across a page break or by an inner rule is one table), a grid near
        no caption is not a table of the paper, and a caption with no grid is kept with empty rows and detected=False. Without captions the raw detections stand."""
        from backend.parsing.captions import bind

        if not captions:
            return raw
        detections = [{"page": page, "bbox": bbox, "rows": rows} for page, rows, bbox in found]
        bound, _ = bind(detections, captions, "table")
        tables: list[Any] = []
        unruled = {}
        if pdf_path and any(index not in bound for index, c in enumerate(captions) if c["kind"] == "table"):
            try:  # a caption with no ruled grid is searched for a ruling-less table by word positions
                unruled = {index: hit for index, hit in geometry_tables.for_captions(pdf_path, captions).items() if index not in bound and captions[index]["kind"] == "table"}
            except Exception:
                unruled = {}
        for index, caption in enumerate(captions):
            grids = sorted(bound.get(index, []), key=lambda item: item["bbox"][1])
            rows = [row for grid in grids for row in grid["rows"]]
            if index in unruled:
                rows, provenance = unruled[index]
                tables.append(PaperTable(table_id=len(tables) + 1, page_number=caption["page"], rows=rows, label=caption["label"], caption=caption["caption"], detected=True, source="geometry", row_provenance=provenance))
                continue
            tables.append(PaperTable(table_id=len(tables) + 1, page_number=caption["page"], rows=rows, label=caption["label"], caption=caption["caption"], detected=bool(grids), source="ruled" if grids else ""))
        return tables

    PARALLEL_MIN_PAGES, MAX_WORKERS = 6, 4  # at least this many pages are worth a pool; at most this many processes (PREREQAI_TABLE_WORKERS=1 turns it off)

    @classmethod
    def _tables_of_pages(cls, pdf_path, pages):
        """[(page number, rows)] of every table pdfplumber finds on `pages` (None: all), in page order. Reading a page's objects is the cost, and pdfminer is pure Python, so a long list of pages is shared between up to MAX_WORKERS forked
        processes (each opens the file and reads its own pages; the results are merged in page order, so the output is the one a single process gives). It stays in this process when the list is short, when only one CPU is available, when
        PREREQAI_TABLE_WORKERS is 1, when other threads are running (a fork then risks a deadlock: the analysis worker is single-threaded, a server process is not), when `fork` does not exist, or when anything in the pool fails."""
        workers = cls._workers(len(pages) if pages else 0)
        if workers > 1:
            try:
                import multiprocessing

                chunks = [pages[index::workers] for index in range(workers)]
                from backend import analysis_jobs

                with multiprocessing.get_context("fork").Pool(workers) as pool:
                    pending = pool.starmap_async(_tables_in, [(pdf_path, chunk) for chunk in chunks])
                    while not pending.ready():
                        pending.wait(0.1)
                        analysis_jobs.check_cancelled()  # leaving the block terminates the pool and its processes
                    results = pending.get()
                return sorted((item for result in results for item in result), key=lambda item: item[0])  # a stable sort: the tables of one page keep their order
            except Exception:  # a cancelled job raises JobCancelled (a BaseException) and is not caught here
                pass
        return _tables_in(pdf_path, pages)

    @classmethod
    def _workers(cls, pages):
        import multiprocessing
        import os
        import threading

        try:
            wanted = int(os.environ.get("PREREQAI_TABLE_WORKERS", cls.MAX_WORKERS))
        except ValueError:
            wanted = cls.MAX_WORKERS
        if pages < cls.PARALLEL_MIN_PAGES or wanted <= 1 or threading.active_count() > 1 or "fork" not in multiprocessing.get_all_start_methods():
            return 1
        return max(1, min(wanted, cls.MAX_WORKERS, os.cpu_count() or 1, pages // 3))

    EDGE_MIN, EDGE_TOLERANCE = 3.0, 1.0  # pdfplumber's default edge_min_length, and how far from level a drawn line may be and still count as horizontal or vertical

    @classmethod
    def _pages_with_table_edges(cls, pdf_path, captions=None):
        """1-based numbers of pages whose drawings give pdfplumber's ruled-line detection a table, or None when that cannot be determined (every page is then examined). The other pages are never loaded into
        pdfplumber, which is where nearly all of this stage's time goes (see _could_hold_a_table). With table `captions`, `reconcile` keeps only the grids near a caption on their own page, so a page
        without one is left out as well: the panels and colour bars of a plot look like a ruled table."""

        try:

            with pymupdf.open(pdf_path) as document:

                kept = set()
                for number, page in enumerate(document, start=1):
                    near = [c["bbox"] for c in captions if c["page"] == number] if captions else None
                    if near == []:
                        continue
                    if near and (page.rotation or page.cropbox != page.mediabox):  # captions and pdfplumber's grids are then measured from different corners
                        near = None
                    if cls._could_hold_a_table(page.get_cdrawings(), near):
                        kept.add(number)
                return kept

        except Exception:

            return None

    CAPTION_MARGIN = 10.0  # points added to the binding distance of a caption, for the difference between MuPDF's and pdfplumber's coordinates
    MAX_EDGES = 4000  # a page with more edges than this is handed to pdfplumber as it is

    @classmethod
    def _could_hold_a_table(cls, drawings, near=None):
        """Whether pdfplumber's ruled-line detection would build a table from a page's drawings (`page.get_cdrawings()`). It is asked with pdfplumber's own table functions on the edges MuPDF has already read, because loading a page
        into pdfplumber parses every path in Python: four scatter plots took it about 30 seconds, only to find no table. With `near` (the boxes of the page's table captions) the table must also be close enough to one to be bound to it. Any doubt answers True, and the page is then loaded as before."""
        from pdfplumber import table as plumber

        from backend.parsing.captions import MAX_GAP, gap

        horizontal = vertical = 0
        edges = []
        for path in drawings:
            for start, end, lone in cls._segments(path):
                dx, dy = abs(end[0] - start[0]), abs(end[1] - start[1])
                if dy <= cls.EDGE_TOLERANCE and dx >= 1:
                    edges.append(cls._edge(start, end, "h"))
                    horizontal += 1
                elif dy >= 1 and (dx <= cls.EDGE_TOLERANCE or lone):  # pdfplumber takes any single line that is not level for a vertical one
                    edges.append(cls._edge(start, end, "v"))
                    vertical += 1
            if len(edges) > cls.MAX_EDGES:
                return True
        if horizontal < 2 or vertical < 2:
            return False
        try:
            merged = plumber.merge_edges(edges, snap_x_tolerance=3, snap_y_tolerance=3, join_x_tolerance=3, join_y_tolerance=3)
            merged = [e for e in merged if e["width" if e["orientation"] == "h" else "height"] >= cls.EDGE_MIN - 0.1]
            cells = plumber.intersections_to_cells(plumber.edges_to_intersections(merged, 3 + cls.EDGE_TOLERANCE, 3 + cls.EDGE_TOLERANCE))
            if near is None or len(cells) < 2:
                return len(cells) > 1
            reach = MAX_GAP["table"] + cls.CAPTION_MARGIN
            for table in plumber.cells_to_tables(cells):
                box = (min(c[0] for c in table), min(c[1] for c in table), max(c[2] for c in table), max(c[3] for c in table))
                if any(gap(box, caption) <= reach for caption in near):
                    return True
            return False
        except Exception:
            return True

    @staticmethod
    def _segments(path):
        """[(start, end, whether it is the path's only line)] of the straight sides of one drawing; a curve counts by its end points, as pdfplumber counts it."""
        items = path.get("items", ())
        found = []
        for item in items:
            kind = item[0]
            if kind == "re":
                x0, y0, x1, y1 = item[1]
                corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
            elif kind == "qu":
                upper_left, upper_right, lower_left, lower_right = item[1]
                corners = [upper_left, upper_right, lower_right, lower_left]
            else:
                found.append((item[1], item[-1], kind == "l" and len(items) == 1))
                continue
            found.extend((corners[i], corners[(i + 1) % 4], False) for i in range(4))
        if path.get("closePath") and items and items[0][0] in "lc" and items[-1][0] in "lc":
            found.append((items[-1][-1], items[0][1], False))
        return found

    @staticmethod
    def _edge(start, end, orientation):
        x0, x1 = sorted((start[0], end[0]))
        top, bottom = sorted((start[1], end[1]))
        if orientation == "h":
            bottom = top
        else:
            x1 = x0
        return {"x0": x0, "x1": x1, "top": top, "bottom": bottom, "width": x1 - x0, "height": bottom - top, "orientation": orientation, "object_type": "line"}

    @staticmethod
    def _pages_with_vector_graphics(pdf_path):
        """1-based numbers of pages that draw any line, rectangle or curve, or None
        when that cannot be determined (every page is then examined)."""

        try:

            with pymupdf.open(pdf_path) as document:

                return {
                    number
                    for number, page in enumerate(document, start=1)
                    if page.get_drawings()
                }

        except Exception:

            return None


def _tables_in(pdf_path, pages):
    """[(page number, rows, bbox)] for the tables pdfplumber's ruled-line detection finds on `pages` (None: every page) of a file, in page order."""
    found = []
    with pdfplumber.open(pdf_path, pages=pages) as pdf:
        from backend import analysis_jobs

        for page in pdf.pages:
            analysis_jobs.check_cancelled()
            for located in page.find_tables():
                table = located.extract()
                if table:
                    found.append((page.page_number, _split_stacked_rows(table), tuple(located.bbox)))
    return found


MIN_STACKED = 3  # fewer lines in every cell of a row may be wrapped text, such as a value above its interval


def _split_stacked_rows(rows):
    """The rows with each stacked one split. A table ruled only around its header and its body gives pdfplumber one row that holds every body row, a line for each. It is split when all its cells hold the same number of lines
    (MIN_STACKED or more); cells that differ cannot be matched line by line and stay as they are."""
    split: list[Any] = []
    for position, row in enumerate(rows):
        lines = [str(cell or "").strip().split("\n") for cell in row]
        if position and len(row) > 2 and len({len(cell) for cell in lines[1:]}) == 1:
            lines[0] = _rejoin_subscripts(lines[0], len(lines[1]))
        height = len(lines[0]) if lines else 0
        if position and len(row) > 1 and height >= MIN_STACKED and all(len(cell) == height for cell in lines):
            split.extend([cell[index].strip() for cell in lines] for index in range(height))
        else:
            split.append(row)
    return split


def _rejoin_subscripts(label, height):
    """A row label whose line holds a subscript or superscript on a line of its own ("l2 Reg" printed as "l Reg" above "2") has more lines than the other cells of its row. Lines of one or two characters are joined to the one above until it has `height` lines, or it is returned as it was."""
    if len(label) <= height:
        return label
    joined: list[str] = []
    extra = len(label) - height
    for line in label:
        if joined and extra and len(line.strip()) <= 2:
            unread = re.match(r"\(cid:\d+\)", joined[-1])  # a glyph the reader could not decode ("l" of "l2 Reg") takes the subscript right after it
            joined[-1] = f"{joined[-1][:unread.end()]}{line.strip()}{joined[-1][unread.end():]}" if unread else f"{joined[-1]} {line.strip()}"
            extra -= 1
        else:
            joined.append(line)
    return joined if len(joined) == height else label
