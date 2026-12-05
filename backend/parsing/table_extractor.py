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

        drawn_pages = self._pages_with_table_edges(pdf_path)

        table_counter = 1

        # No page draws anything: nothing can be found, so the file is not opened a third time (which
        # parses every page object). Otherwise pdfplumber is told which pages it will be asked about.
        if drawn_pages is not None and not drawn_pages:
            paper.tables = self.reconcile(tables, [], self._captions(pdf_path), pdf_path)
            return paper

        found = self._tables_of_pages(pdf_path, sorted(drawn_pages) if drawn_pages else None)

        for page_number, table, _ in found:

            tables.append(PaperTable(table_id=table_counter, page_number=page_number, rows=table))

            table_counter += 1

        paper.tables = self.reconcile(tables, found, self._captions(pdf_path), pdf_path)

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
    def _pages_with_table_edges(cls, pdf_path):
        """1-based numbers of pages whose drawings could give pdfplumber's ruled-line detection a table, or None when that cannot be determined (every page is then examined). A ruled table needs at least two horizontal and two vertical
        edges (a drawn line, or a side of a rectangle) at least EDGE_MIN long that cross, so a page with fewer cannot hold one and its objects are never loaded: loading a page's objects was 2.5 of the 2.8 seconds this stage took on a 43-page
        paper. The count is deliberately generous (a curve or a quadrilateral may be any edge), so a page that pdfplumber would find a table on is never left out; the result is identical to examining every page that draws anything."""

        try:

            with pymupdf.open(pdf_path) as document:

                return {number for number, page in enumerate(document, start=1) if cls._could_hold_a_table(page.get_drawings())}

        except Exception:

            return None

    @classmethod
    def _could_hold_a_table(cls, drawings):
        horizontal = vertical = 0
        for path in drawings:
            for item in path.get("items", ()):
                kind = item[0]
                if kind == "l":
                    dx, dy = abs(item[2].x - item[1].x), abs(item[2].y - item[1].y)
                    horizontal += dy <= cls.EDGE_TOLERANCE and dx >= cls.EDGE_MIN
                    vertical += dx <= cls.EDGE_TOLERANCE and dy >= cls.EDGE_MIN
                elif kind == "re":
                    width, height = abs(item[1].x1 - item[1].x0), abs(item[1].y1 - item[1].y0)
                    horizontal += 2 * (width >= cls.EDGE_MIN)
                    vertical += 2 * (height >= cls.EDGE_MIN)
                else:  # a curve or a quadrilateral: any of its sides may be an edge
                    horizontal += 2
                    vertical += 2
            if horizontal >= 2 and vertical >= 2:
                return True
        return False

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
                    found.append((page.page_number, table, tuple(located.bbox)))
    return found
