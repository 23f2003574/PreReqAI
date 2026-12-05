"""A prerequisite's justification is quoted from the paper or says it is not discussed there; static background text is never presented as evidence about the paper."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.models import DetectedConcept, Paragraph
from backend.models.paper import Prerequisite
from backend.pipeline.research_paper_pipeline import ResearchPaperPipeline
from backend.prerequisites import PrerequisiteJustificationEngine

pytestmark = pytest.mark.prereqai
NOT_DISCUSSED = "Implied by the registry rule, not discussed in this paper."
DPO = Path(__file__).resolve().parents[1] / "prereqai_eval" / "benchmark" / "pdfs" / "dpo.pdf"


def fake(paragraphs, prerequisites, pages=((1, ""),)):
    return SimpleNamespace(paragraphs=paragraphs, pages=[SimpleNamespace(page_number=n, text=t) for n, t in pages], prerequisites=prerequisites, prerequisite_justifications=[],
                           concepts=[DetectedConcept(name="Attention", domain="x", occurrences=1)])


def text_page(*sentences):
    return " ".join(sentences)


def test_a_prerequisite_the_paper_discusses_is_justified_by_its_own_exact_sentence():
    sentence = "Probability describes how likely each outcome of the model is."
    paper = fake([Paragraph(1, "Background", sentence, 1)], [Prerequisite(concept="Probability", reason="r", confidence=1.0)], pages=[(1, sentence)])
    item = PrerequisiteJustificationEngine().justify(paper).prerequisite_justifications[0]
    assert item.basis == "paper_mention" and item.evidence_grade == "mention" and item.evidence[0]["sentence"] == sentence and sentence in item.justification and item.evidence[0]["relation"] == "mention"
    assert item.justification.startswith("The paper mentions Probability but does not say it is needed")
    assert item.evidence[0]["page_number"] == 1 and item.evidence[0]["about"] == "Probability"


def test_a_sentence_about_only_a_concept_that_needs_the_prerequisite_is_not_evidence_for_it():
    sentence = "Attention weighs every token against every other token in the sequence."
    paper = fake([Paragraph(1, "Method", sentence, 1)], [Prerequisite(concept="Linear Algebra", reason="r", confidence=1.0, evidence=[{"concept": "Attention", "relation": "direct", "occurrences": 3}])],
                 pages=[(1, sentence)])
    item = PrerequisiteJustificationEngine().justify(paper).prerequisite_justifications[0]
    assert item.basis == "registry_rule" and item.evidence_grade == "none" and item.evidence == [] and item.justification == NOT_DISCUSSED


def test_a_prerequisite_with_no_evidence_in_the_paper_says_so_and_keeps_the_generic_text_apart():
    sentence = "Attention weighs every token against every other token in the sequence."
    paper = fake([Paragraph(1, "Method", sentence, 1)], [Prerequisite(concept="Information Theory", reason="r", confidence=1.0)], pages=[(1, sentence)])
    item = PrerequisiteJustificationEngine().justify(paper).prerequisite_justifications[0]
    assert item.justification == NOT_DISCUSSED and item.basis == "registry_rule" and item.evidence == []
    assert "diffusion" not in item.generic_explanation.lower() and item.generic_explanation not in item.justification


def test_a_sentence_missing_from_its_page_is_never_quoted_and_at_most_two_are():
    sentence = "Probability describes how likely each outcome of the model is."
    prerequisite = [Prerequisite(concept="Probability", reason="r", confidence=1.0)]
    assert PrerequisiteJustificationEngine().justify(fake([Paragraph(1, "Background", sentence, 1)], prerequisite, pages=[(1, "Something else entirely.")])).prerequisite_justifications[0].basis == "registry_rule"
    many = [Paragraph(i, "Background", f"Probability number {i} describes how likely each outcome of the model is.", 1) for i in range(1, 6)]
    page = " ".join(p.content for p in many)
    item = PrerequisiteJustificationEngine().justify(fake(many, prerequisite, pages=[(1, page)])).prerequisite_justifications[0]
    assert len(item.evidence) == 2 and all(q["sentence"] in page for q in item.evidence)


@pytest.fixture(scope="module")
def dpo():
    return ResearchPaperPipeline().run(str(DPO))


def test_dpo_justifications_quote_the_paper_exactly_and_never_invent_diffusion(dpo):
    paper = dpo.paper if hasattr(dpo, "paper") else dpo
    pages = {p.page_number: p.text for p in paper.pages}
    assert paper.prerequisite_justifications
    for item in paper.prerequisite_justifications:
        assert item.basis in ("paper_evidence", "paper_mention", "registry_rule")
        if item.basis == "registry_rule":
            assert item.justification == NOT_DISCUSSED and item.evidence == []
        else:
            assert 1 <= len(item.evidence) <= 2
            for quote in item.evidence:
                assert quote["sentence"] in pages[quote["page_number"]] and (quote["sentence"] in item.justification or quote["relation"] == "mention" and item.basis == "paper_evidence")
        assert "diffusion" not in (item.justification + item.generic_explanation).lower() or "diffusion" in " ".join(q["sentence"].lower() for q in item.evidence)
