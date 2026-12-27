"""A title set in small capitals is one title (reported 26 Dec 2026): Kipf and Welling's "Semi-Supervised Classification with Graph Convolutional Networks" was shown as
"S EMI -S UPERVISED C LASSIFICATION WITH G RAPH C ONVOLUTIONAL N ETWORKS", because each large first letter and its smaller letters are separate spans of one word."""
import pymupdf

from backend.ingestion.document_metadata_extractor import DocumentMetadataExtractor, _join_spans


def span(text, x0, x1, size):
    return {"text": text, "bbox": (x0, 0, x1, size), "size": size}


def test_spans_that_touch_are_one_word_and_a_word_break_is_kept():
    spans = [span("S", 100, 110, 17), span("EMI", 110, 140, 14), span("-S", 140, 156, 17), span("UPERVISED ", 156, 230, 14), span("C", 232, 242, 17), span("LASSIFICATION", 242, 330, 14)]
    assert _join_spans(spans) == "SEMI-SUPERVISED CLASSIFICATION"


def test_separate_words_in_separate_spans_keep_their_space():
    assert _join_spans([span("Direct", 10, 50, 12), span("Preference", 58, 120, 12), span("Optimization", 128, 200, 12)]) == "Direct Preference Optimization"


def test_a_page_set_in_small_capitals_gives_one_title(tmp_path):
    path = tmp_path / "caps.pdf"
    document = pymupdf.open()
    page = document.new_page()
    x = 72.0
    for part, size in (("S", 17), ("EMI", 14), ("-S", 17), ("UPERVISED", 14)):  # the large first letter and the smaller rest of each word are separate spans, as small capitals are set
        page.insert_text((x, 100), part, fontsize=size)
        x += pymupdf.get_text_length(part, fontsize=size)
    document.save(path)
    assert DocumentMetadataExtractor._title_from_first_page(pymupdf.open(path)) == "SEMI-SUPERVISED"
