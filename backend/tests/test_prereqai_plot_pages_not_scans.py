"""A plot on a text page is not reported as a scan (reported 26 Dec 2026): axis labels and legends recognised from an image made a readable page count as scanned and mixed garbled labels into its text."""
from types import SimpleNamespace

import pytest

from backend.ingestion.pdf_ingestion_engine import _reads_as_passage
from backend.platform.prereqai_platform import _ocr_warning

pytestmark = pytest.mark.prereqai


def test_plot_labels_are_not_a_passage_but_scanned_prose_is():
    assert not _reads_as_passage("learning_rate = 1\nlearning_rate = 0.5\n1s\ny\n2 8\nfl\nEnsemble predictions\nTraining set")
    assert _reads_as_passage("Scaled dot-product attention applies a softmax\nover the query and key scores to weight the values.")


def test_a_text_page_with_a_recognised_image_is_not_called_a_scan():
    page = SimpleNamespace(page_number=4, ocr=True, ocr_regions=1, ocr_rotation=90, ocr_error="", ocr_warning="", ocr_stopped=False)
    notes = " ".join(_ocr_warning(SimpleNamespace(pages=[page])))
    assert "are scans" not in notes and "rotated" not in notes and "readable text layer" in notes
