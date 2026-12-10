"""The analysis computes the quotable sentences once per unchanged paper and compiles a term pattern once, without changing any report."""
import json
from pathlib import Path

import pytest

from backend import evidence
from backend.concepts import custom_prerequisites
from backend.pipeline.research_paper_pipeline import ResearchPaperPipeline

pytestmark = pytest.mark.prereqai
ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "examples" / "prerequisites" / "sample-paper.pdf"
REAL = ROOT / "backend" / "prereqai_eval" / "benchmark" / "pdfs" / "mixtral.pdf"


def _report(path):
    result = ResearchPaperPipeline().run(str(path))
    return json.dumps(result.report, sort_keys=True, default=str)


def test_quotable_sentences_are_computed_once_per_unchanged_paper(monkeypatch):
    calls = []
    original = evidence._quotable_sentences
    monkeypatch.setattr(evidence, "_quotable_sentences", lambda paper: calls.append(1) or original(paper))
    paper = ResearchPaperPipeline().run(str(SAMPLE)).paper
    after_run = len(calls)
    assert after_run == 1
    first = evidence.quotable_sentences(paper)
    first.clear()  # callers sort and edit their list: the cached one is not theirs
    assert evidence.quotable_sentences(paper) and len(calls) == after_run


def test_a_changed_paper_is_computed_again():
    paper = ResearchPaperPipeline().run(str(SAMPLE)).paper
    before = evidence.quotable_sentences(paper)
    paper.paragraphs = paper.paragraphs[len(paper.paragraphs) // 2:]
    after = evidence.quotable_sentences(paper)
    assert 0 < len(after) < len(before)


def test_a_term_pattern_is_compiled_once():
    custom_prerequisites._term_pattern.cache_clear()
    for _ in range(3):
        custom_prerequisites._mentions("Attention and attention again", {"attention": "Attention"})
    info = custom_prerequisites._term_pattern.cache_info()
    assert (info.misses, info.hits) == (1, 2)


@pytest.mark.parametrize("path", [SAMPLE, REAL])
def test_reports_equal_those_of_the_uncached_computation(path, monkeypatch):
    cached = _report(path)
    monkeypatch.setattr(evidence, "quotable_sentences", evidence._quotable_sentences)
    for module in ("backend.retrieval", "backend.tutor.grounding", "backend.prerequisites.concept_roles", "backend.prerequisites.prerequisite_justification_engine", "backend.graph.typed_relationships", "backend.parsing.equation_links"):
        mod = __import__(module, fromlist=["x"])
        if hasattr(mod, "quotable_sentences"):
            monkeypatch.setattr(mod, "quotable_sentences", evidence._quotable_sentences)
    assert _report(path) == cached
