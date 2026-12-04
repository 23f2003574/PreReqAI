"""Candidate terms are one per normalised spelling, and a candidate the paper itself says builds on a known subject gets a quoted, unconfirmed proposal that changes nothing."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend import custom_concepts
from backend.concepts import candidate_terms
from backend.concepts.concept_registry import ConceptRegistry
from backend.concepts.custom_prerequisites import propose_for_candidates
from backend.models import Paragraph
from backend.pipeline.research_paper_pipeline import ResearchPaperPipeline

pytestmark = pytest.mark.prereqai
PDFS = Path(__file__).resolve().parents[1] / "prereqai_eval" / "benchmark" / "pdfs"


def item(term, score=5, mentions=3, reason="repeated"):
    return {"term": term, "score": score, "reason": reason, "mentions": mentions, "sentence": f"The {term} matters.", "page_number": 1, "section": "Method"}


def test_plural_hyphen_and_space_spellings_merge_into_the_best_scored_one():
    merged = candidate_terms.merge_variants([item("reward function", 9, 6), item("reward functions", 7, 4, "named by the paper as a term"), item("win rate", 4), item("reference-model", 3), item("reference model", 5)])
    by_term = {m["term"]: m for m in merged}
    assert set(by_term) == {"reward function", "win rate", "reference model"}
    assert by_term["reward function"]["variants"] == ["reward functions"] and by_term["reward function"]["mentions"] == 6  # not 10: the singular's count contains the plural's
    assert "named by the paper as a term" in by_term["reward function"]["reason"] and "variants" not in by_term["win rate"]
    assert by_term["reference model"]["variants"] == ["reference-model"]


def test_merge_changes_nothing_for_distinct_terms():
    one = [item("partition function"), item("sampling temperature", 3)]
    assert candidate_terms.merge_variants(one) == one


def paper(*sentences):
    return SimpleNamespace(paragraphs=[Paragraph(i, "Method", s, 1) for i, s in enumerate(sentences, 1)])


def test_a_candidate_the_paper_says_builds_on_a_known_subject_gets_a_quoted_unconfirmed_proposal():
    sentence = "The gizmo kernel builds on linear algebra and nothing else."
    found = propose_for_candidates(paper(sentence, "The gizmo kernel is fast."), [item("gizmo kernel")])
    assert len(found) == 1 and found[0]["concept"] == "gizmo kernel" and found[0]["prerequisite"] == "Linear Algebra"
    assert found[0]["sentence"] == sentence and found[0]["source"] == "candidate_term" and found[0]["confirmed"] is False and found[0]["cue"].startswith("builds")


def test_a_variant_spelling_matches_and_a_candidate_with_no_stated_cue_gets_nothing():
    found = propose_for_candidates(paper("Gizmo kernels are based on probability theory in this paper."), [dict(item("gizmo kernel"), variants=["gizmo kernels"])])
    assert [(f["concept"], f["prerequisite"]) for f in found] == [("gizmo kernel", "Probability")]
    assert propose_for_candidates(paper("The gizmo kernel is used with linear algebra."), [item("gizmo kernel")]) == []
    assert propose_for_candidates(paper("anything"), []) == []


def test_proposals_never_write_to_the_custom_store_or_the_registry(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_CUSTOM_CONCEPTS", str(tmp_path / "custom.json"))
    before = sorted(c.name for c in ConceptRegistry(custom=True).all())
    assert propose_for_candidates(paper("The gizmo kernel builds on linear algebra."), [item("gizmo kernel")])
    assert not (tmp_path / "custom.json").exists() and custom_concepts.load()[0] == [] and sorted(c.name for c in ConceptRegistry(custom=True).all()) == before


def test_a_real_paper_reports_one_candidate_per_spelling_and_the_new_report_key():
    result = ResearchPaperPipeline().run(str(PDFS / "chain-of-thought.pdf"))
    report = result.report if hasattr(result, "report") else None
    paper_ = getattr(result, "paper", result)
    found = candidate_terms.find(paper_)
    keys = [candidate_terms._norm(c["term"]) for c in found]
    assert len(keys) == len(set(keys)) and any("variants" in c for c in found)
    assert all(v != c["term"] for c in found for v in c.get("variants", []))
    from backend.reporting.learning_report_generator import LearningReportGenerator

    document = LearningReportGenerator().generate(paper_) if report is None else report
    assert "candidate_prerequisite_proposals" in document and isinstance(document["candidate_prerequisite_proposals"], list)
