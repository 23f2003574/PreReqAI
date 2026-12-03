"""A paper's own abbreviation of a registry concept is that concept, and a fragment is not a term (DPO listed "Bradley-Terry (BT)" beside the detected Bradley-Terry Model; Constitutional AI listed "Models Finetuned Preference Model (PM)")."""
from pathlib import Path

import pytest

from backend.concepts.concept_registry import ConceptRegistry
from backend.concepts.rule_based_concept_detector import RuleBasedConceptDetector
from backend.concepts.unrecognised_term_diagnostics import find_unrecognised_terms, local_acronyms
from backend.models import Paper, Paragraph

pytestmark = pytest.mark.prereqai
REGISTRY = ConceptRegistry()
PAPERS = Path(__file__).resolve().parents[1] / "prereqai_eval"


def test_a_phrase_that_is_part_of_a_registry_term_is_that_concept():
    text = "We use the Bradley-Terry (BT) setup."
    assert local_acronyms(text, REGISTRY) == {"BT": "Bradley-Terry Model"}
    assert find_unrecognised_terms(text, REGISTRY) == []


def test_a_fragment_ending_in_a_registry_alias_is_that_concept_not_a_new_term():
    text = "Models Finetuned Preference Model (PM) scores were used."
    assert local_acronyms(text, REGISTRY) == {"PM": "Reward Model"}
    assert find_unrecognised_terms(text, REGISTRY) == []


def test_a_genuinely_new_definition_is_still_reported_with_the_words_the_abbreviation_stands_for():
    text = "Graph Isomorphism Network (GIN) is used. Our Natural Language Processing (NLP) system."
    assert find_unrecognised_terms(text, REGISTRY) == ["Graph Isomorphism Network (GIN)", "Natural Language Processing (NLP)"]
    assert local_acronyms(text, REGISTRY) == {}


def test_an_acronym_that_does_not_abbreviate_the_phrase_is_ignored():
    assert find_unrecognised_terms("Figure Three (SOTA) is shown.", REGISTRY) == []


def test_a_fragment_that_resolves_to_nothing_is_not_proposed():
    assert find_unrecognised_terms("Models Trained Results (MTR) were good.", REGISTRY) == []


def _found(text):
    paper = Paper(source_path="x.pdf", metadata=None)
    paper.paragraphs = [Paragraph(1, "Body", text)]
    return RuleBasedConceptDetector().detect(paper)


def test_later_uses_of_the_acronym_are_mentions_of_the_concept():
    base = "The Bradley-Terry model is common. We fit the Bradley-Terry (BT) setup. "
    once = {c.name: c.occurrences for c in _found(base).concepts}
    more = {c.name: c.occurrences for c in _found(base + "BT scores are noisy. BT again, and BT.").concepts}
    assert more["Bradley-Terry Model"] == once["Bradley-Terry Model"] + 3
    assert _found(base).unrecognised_terms == []


@pytest.mark.parametrize("pdf,gone", [("benchmark/pdfs/dpo.pdf", "Bradley-Terry (BT)"), ("heldout/pdfs/constitutional-ai.pdf", "Models Finetuned Preference Model (PM)")])
def test_the_real_papers_no_longer_list_the_false_candidates(pdf, gone):
    from backend.platform.prereqai_platform import PreReqAIPlatform

    report = PreReqAIPlatform().analyze(str(PAPERS / pdf))
    terms = (report.get("report") or report).get("not_analysed_terms", [])
    assert gone not in terms
