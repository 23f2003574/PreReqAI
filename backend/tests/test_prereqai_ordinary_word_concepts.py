"""Registry-wide guard on concepts whose names are ordinary words of other fields: payments tokenization, a lexicographer's language model and an engine's fine-tuning yield no concept; real ML text keeps them."""
import pytest

from backend.concepts.concept_registry import ConceptRegistry
from backend.prereqai_eval import negative_controls as nc

pytestmark = pytest.mark.prereqai
GUARDED = ("Tokenization", "Fine-Tuning", "Large Language Model")


def test_the_guarded_concepts_are_declared_ambiguous_with_phrases_and_cues():
    by_name = {c.name: c for c in ConceptRegistry().all()}
    for name in GUARDED:
        assert by_name[name].ambiguous and by_name[name].technical and by_name[name].context, name


def test_payments_and_lexicography_documents_yield_no_ml_concept_or_prerequisite():
    report = nc.evaluate({name: nc.CONTROLS[name] for name in ("payments-tokenization", "lexicography")})
    assert report["clean"] == 1.0, report["controls"]


def test_a_machine_learning_paper_keeps_the_guarded_concepts():
    row = nc.evaluate({"ml-tokenization": nc.POSITIVE_CONTROLS["ml-tokenization"]})["controls"]["ml-tokenization"]
    assert set(GUARDED) <= set(row["concepts"]), row


def test_the_whole_negative_corpus_is_still_clean_and_earlier_positives_unchanged():
    assert nc.evaluate()["clean"] == 1.0 and len(nc.CONTROLS) >= 22
    positives = nc.evaluate({k: v for k, v in nc.POSITIVE_CONTROLS.items() if k != "ml-tokenization"})["controls"]
    assert {"Backpropagation", "Dropout"} <= set(positives["ml-short"]["concepts"])
    assert {"Message Passing", "Graph Neural Network"} <= set(positives["gnn-short"]["concepts"])
