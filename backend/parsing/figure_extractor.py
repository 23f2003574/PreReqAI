from typing import Any
import pymupdf as fitz  # PyMuPDF; "import fitz" prints a deprecation notice to stdout

from backend.models import Paper, PaperFigure


class FigureExtractor:
    """
    Extracts figure metadata from a research paper.

    Images are not exported yet.
    This stage simply identifies them and records
    where they exist inside the document.
    """

    def extract(
        self,
        pdf_path: str,
        paper: Paper,
    ) -> Paper:

        # closed even when an image fails to decode, like the other PDF readers
        with fitz.open(pdf_path) as document:

            figures = []
            regions = []  # [{page, bbox, figure}] where each picture sits, for binding it to a caption

            figure_counter = 1

            for page_number, page in enumerate(document, start=1):

                for image_index, image in enumerate(page.get_images(full=True), start=1):

                    xref = image[0]

                    pixmap = fitz.Pixmap(document, xref)

                    figures.append(
                        PaperFigure(
                            figure_id=figure_counter,
                            page_number=page_number,
                            image_index=image_index,
                            width=pixmap.width,
                            height=pixmap.height,
                        )
                    )
                    try:
                        for rect in page.get_image_rects(xref):
                            regions.append({"page": page_number, "bbox": tuple(rect), "figure": figures[-1]})
                    except Exception:  # a picture whose place cannot be read stays unbound
                        pass

                    figure_counter += 1

            drawings = self._drawings(document)

        paper.figures = self.reconcile(figures, regions, self._captions(pdf_path), drawings)

        return paper

    @staticmethod
    def _captions(pdf_path):
        from backend.parsing.captions import find_captions

        try:
            return [c for c in find_captions(pdf_path) if c["kind"] == "figure"]
        except Exception:  # a caption search that fails leaves the raw pictures as they were
            return []

    CLUSTER_GAP = 4.0  # points: drawing paths closer than this are one drawing (the axes, ticks, bars and lines of one plot)
    MIN_CLUSTER_PATHS = 3  # a cluster of fewer paths is a rule or a box, not a plot

    @staticmethod
    def _clusters(rects, gap):
        """Bounding boxes of the connected groups of `rects` (rects within `gap` of each other join), with how many paths each holds."""
        parents = list(range(len(rects)))

        def find(i):
            while parents[i] != i:
                parents[i] = parents[parents[i]]
                i = parents[i]
            return i

        order = sorted(range(len(rects)), key=lambda i: rects[i][0])
        for position, i in enumerate(order):
            root = find(i)
            for j in order[position + 1:]:
                if rects[j][0] > rects[i][2] + gap:
                    break
                if rects[j][1] <= rects[i][3] + gap and rects[j][3] >= rects[i][1] - gap:
                    other = parents[j] if parents[j] == root else find(j)
                    if other != root:
                        parents[other] = root
        groups: dict[int, list] = {}
        for i, rect in enumerate(rects):
            groups.setdefault(find(i), []).append(rect)
        return [((min(r[0] for r in g), min(r[1] for r in g), max(r[2] for r in g), max(r[3] for r in g)), len(g)) for g in groups.values()]

    @staticmethod
    def _drawings(document):
        """{page: [bbox of each sizeable vector drawing]}: figures drawn with vector graphics have no embedded picture. A plot is many small paths, so the paths of a page are clustered first and each cluster big enough
        (and made of enough paths) is one drawing; a single sizeable path is one as before."""
        found = {}
        for number, page in enumerate(document, start=1):
            try:
                rects = [tuple(d["rect"]) for d in page.get_cdrawings()]
                width = page.rect.width
                boxes = [tuple(d) for d in rects if d[2] - d[0] > 40 and d[3] - d[1] > 40 and d[2] - d[0] < width * 0.95]
                for box, count in FigureExtractor._clusters([r for r in rects if r[2] - r[0] < width * 0.95], FigureExtractor.CLUSTER_GAP):
                    if count >= FigureExtractor.MIN_CLUSTER_PATHS and box[2] - box[0] > 40 and box[3] - box[1] > 40 and box[2] - box[0] < width * 0.95 and box not in boxes:
                        boxes.append(box)
            except Exception:
                boxes = []
            if boxes:
                found[number] = boxes
        return found

    @staticmethod
    def reconcile(raw, regions, captions, drawings=None):
        """The figures of the paper, decided by its captions (see backend/parsing/captions.py): the pictures bound to one caption are one figure (sub-figures), a picture near no caption (a logo, a badge) is not
        a figure of the paper, and a caption with only vector drawings near it is a figure detected_by="drawing"; one with neither is kept as "caption_only". Without figure captions the raw pictures stand."""
        from backend.parsing.captions import MAX_GAP, bind, gap

        if not captions:
            return raw
        bound, _ = bind(regions, captions, "figure")
        figures: list[Any] = []
        for index, caption in enumerate(captions):
            pictures = [region["figure"] for region in bound.get(index, [])]
            if pictures:
                largest = max(pictures, key=lambda f: f.width * f.height)
                figures.append(PaperFigure(figure_id=len(figures) + 1, page_number=caption["page"], image_index=largest.image_index, width=largest.width, height=largest.height,
                                           label=caption["label"], caption=caption["caption"], detected_by="image"))
                continue
            drawn = [box for box in (drawings or {}).get(caption["page"], []) if gap(box, caption["bbox"]) <= MAX_GAP["figure"]]
            figures.append(PaperFigure(figure_id=len(figures) + 1, page_number=caption["page"], image_index=0, width=0, height=0, label=caption["label"], caption=caption["caption"],
                                       detected_by="drawing" if drawn else "caption_only"))
        return figures
