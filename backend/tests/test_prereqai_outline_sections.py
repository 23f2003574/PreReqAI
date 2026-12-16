"""Section detection uses the PDF's embedded outline (16 Dec audit task 6): on every bundled paper that has one, the detected headings match it (precision and recall at least 0.95), a figure
label that looks like a numbered heading is not a section, and a paper without an outline is parsed exactly as before."""
import glob
import os

import pymupdf
import pytest

from backend.ingestion.pdf_ingestion_engine import PDFIngestionEngine, read_outline
from backend.parsing.scientific_section_parser import _KEPT_WITH_OUTLINE, ScientificSectionParser, _plain

pytestmark = pytest.mark.prereqai
PDFS = sorted(glob.glob("backend/prereqai_eval/*/pdfs/*.pdf")) + ["examples/prerequisites/sample-paper.pdf"]
GQA_AT_BASELINE = ["Front Matter", "Abstract", "Introduction", "2.1 Uptraining", "2.2 Grouped-query attention", "Experimental setup", "3.2 Main results", "3.3 Ablations", "4 Related Work",
                   "5 Conclusion", "Limitations", "Acknowlegements", "References", "A Training Stability"]  # the sections at a6e0c5c, before the outline was read
UNNUMBERED = {"front matter", "abstract", "references", "acknowledgements", "acknowledgments", "acknowlegements", "full paper"}


def _same(a, b):
    return a == b or a.startswith(b[:25]) or b.startswith(a[:25])


@pytest.fixture(scope="module")
def parsed():
    found = {}
    for path in PDFS:
        document = PDFIngestionEngine().ingest(path)
        outline = [_plain(title) for _, title, _ in document.outline]
        found[os.path.basename(path)] = (outline, ScientificSectionParser().parse(document))
    return found


def test_five_bundled_papers_carry_an_outline_and_gqa_and_the_sample_have_none(parsed):
    assert sorted(name for name, (outline, _) in parsed.items() if not outline) == ["gqa.pdf", "sample-paper.pdf"] and len(parsed) == 7


def test_headings_match_the_outline_on_every_outlined_paper(parsed):
    for name, (outline, paper) in parsed.items():
        if not outline:
            continue
        detected = [_plain(s.title) for s in paper.sections if _plain(s.title) not in UNNUMBERED and not _KEPT_WITH_OUTLINE.match(s.title)]
        recall = sum(any(_same(t, d) for d in detected) for t in outline) / len(outline)
        precision = sum(any(_same(d, t) for t in outline) for d in detected) / len(detected)
        assert recall >= 0.95 and precision >= 0.95, (name, recall, precision)
        assert all(s.heading_source == "outline" for s in paper.sections if _plain(s.title) not in UNNUMBERED and not _KEPT_WITH_OUTLINE.match(s.title))


def test_dpo_keeps_its_subsections(parsed):  # the audit measured recall 0.62 here: 6.1/6.2 and A.1-A.6 were folded into their parents
    outline, paper = parsed["dpo.pdf"]
    assert len([s for s in paper.sections if _plain(s.title) not in UNNUMBERED and not _KEPT_WITH_OUTLINE.match(s.title)]) == len(outline) == 29
    assert "Author Contributions" in [s.title for s in paper.sections]  # an unnumbered back-matter heading the outline leaves out is kept


def test_papers_without_an_outline_are_parsed_as_before(parsed):
    assert [s.title for s in parsed["gqa.pdf"][1].sections] == GQA_AT_BASELINE
    assert [s.title for s in parsed["sample-paper.pdf"][1].sections] == ["Front Matter", "Abstract", "1 Introduction", "2 Method", "3 Experiments"]
    assert all(s.heading_source != "outline" for name in ("gqa.pdf", "sample-paper.pdf") for s in parsed[name][1].sections)


def _synthetic(tmp_path, outline):
    pdf = pymupdf.open()
    page = pdf.new_page()
    y = 72
    for size, line in ((16, "A Small Test Paper"), (12, "1 Introduction"), (10, "Sequence models read text one token at a time and keep a state between tokens."),
                       (10, "We study how that state changes during training on a small corpus of documents."), (12, "2 Method"),
                       (10, "The model is trained with a cross-entropy loss on next-token prediction for ten epochs."), (12, "3 Revisions"),
                       (10, "Figure 1: accuracy against the number of revisions made by the critic, for each model size."), (12, "3 Results"),
                       (10, "Accuracy rises with the number of training epochs and then levels off after the fifth epoch.")):
        page.insert_text((72, y), line, fontsize=size, fontname="hebo" if size == 12 else "helv")
        y += 24
    if outline:
        pdf.set_toc([[1, "Introduction", 1], [1, "Method", 1], [1, "Results", 1]])
    path = tmp_path / f"synthetic-{bool(outline)}.pdf"
    pdf.save(path)
    return str(path)


def test_an_outline_rejects_a_figure_label_that_looks_like_a_heading_and_its_absence_changes_nothing(tmp_path):
    with_outline = PDFIngestionEngine().ingest(_synthetic(tmp_path, True))
    assert [t for _, t, _ in with_outline.outline] == ["Introduction", "Method", "Results"]
    titles = [s.title for s in ScientificSectionParser().parse(with_outline).sections]
    assert "3 Revisions" not in titles and {"1 Introduction", "2 Method", "3 Results"} <= set(titles)
    plain = PDFIngestionEngine().ingest(_synthetic(tmp_path, False))
    assert plain.outline == [] and "3 Revisions" in [s.title for s in ScientificSectionParser().parse(plain).sections]  # the fallback the outline corrects


def test_a_damaged_outline_is_ignored():
    class Broken:
        page_count = 3

        def get_toc(self, simple=True):
            raise ValueError("bad outline")
    assert read_outline(Broken()) == []
    class Odd:
        page_count = 2

        def get_toc(self, simple=True):
            return [[1, "  Intro  ", 1], [1, "", 1], [2, "Beyond", 9], [1, "Method"]]
    assert read_outline(Odd()) == [(1, "Intro", 1)]
