"""Vector figures (plots drawn as many small paths) are located by clustering the paths near their caption (backend/parsing/figure_extractor.py)."""
from types import SimpleNamespace

import pymupdf

from backend.parsing.figure_extractor import FigureExtractor
from backend.prereqai_eval import caption_eval


def test_small_paths_of_one_plot_form_one_cluster_and_distant_paths_do_not():
    plot = [(100 + 10 * i, 100, 108 + 10 * i, 100 + 12 * i) for i in range(8)]
    far = [(400, 500, 410, 510), (412, 500, 420, 512)]
    clusters = FigureExtractor._clusters(plot + far, 4.0)
    boxes = sorted(box for box, _ in clusters)
    assert [count for _, count in sorted(clusters)] == [8, 2] and boxes[0][0] == 100 and boxes[0][2] == 178


def test_a_synthetic_vector_plot_is_located_by_its_drawing_and_a_caption_without_any_is_caption_only(tmp_path):
    document = pymupdf.open()
    page = document.new_page()
    for i in range(10):  # a bar chart: ten small filled rectangles, none of them 40 points in both directions
        page.draw_rect(pymupdf.Rect(100 + 20 * i, 200 - 8 * i - 10, 112 + 20 * i, 200), fill=(0.2, 0.3, 0.8))
    page.draw_line((95, 200), (310, 200))  # the axes join the bars into one drawing
    page.draw_line((95, 90), (95, 200))
    page.insert_text((100, 230), "Figure 1: A bar chart drawn as vector paths.", fontsize=10)
    page.insert_text((100, 760), "Figure 2: A figure that exists only as this caption.", fontsize=10)
    path = tmp_path / "v.pdf"
    document.save(path)
    holder = SimpleNamespace(tables=[], figures=[])
    FigureExtractor().extract(str(path), holder)  # type: ignore[arg-type]
    by_label = {f.label: f.detected_by for f in holder.figures}
    assert by_label == {"1": "drawing", "2": "caption_only"}  # nothing is invented for a caption with no drawing near it


def test_the_shipped_papers_locate_nearly_every_figure_and_invent_none():
    report = caption_eval.evaluate()
    assert report["figure_located"] >= 0.98 and report["phantom_free"] == 1.0 and report["label_agreement"] >= 0.97
