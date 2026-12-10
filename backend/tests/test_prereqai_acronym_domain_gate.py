"""An acronym alone does not make a document machine learning: SGD the currency, PPO the insurance plan, RAG the status colour, PCA the pump, NeRF the game patch and a Gan river yield no concept, while genuine papers keep theirs."""
import pytest

from backend.concepts import rule_based_concept_detector as det
from backend.prereqai_eval import domain_controls

pytestmark = pytest.mark.prereqai


def test_is_acronym_separates_spelled_out_terms_from_short_capitalised_ones():
    assert all(det._is_acronym(t) for t in ("SGD", "PPO", "NeRF", "MoCo", "RAG"))
    assert not any(det._is_acronym(t) for t in ("gradient descent", "Monte Carlo", "Adam", "fine-tuning", "LoRA ", "backprop"))


def test_the_domain_controls_stay_mostly_clean_and_the_ml_positives_keep_their_concepts():
    report = domain_controls.evaluate()
    assert report["negatives"] == 21 and report["clean"] >= 20 and report["positives_kept"] == 1.0
    for field_clean in ("payments and finance", "medicine", "HPC", "linguistics"):
        row = report["by_field"][field_clean]
        assert row["clean"] == row["documents"], field_clean
    assert not {"payments-sgd", "health-insurance", "project-rag", "medicine-pca", "gaming-nerf", "geology-gan"} & set(report["leaks"])


def test_the_known_overlaps_are_reported_not_hidden():
    leaks = domain_controls.evaluate()["leaks"]
    assert "statistics-mle" in leaks and not {"epidemiology", "forestry", "economics-value"} & set(leaks)  # statistics uses the same words for the same ideas (stated in the module docstring); the three homonyms need machine-learning context


def test_an_acronym_repeated_in_a_real_ml_paper_still_counts(tmp_path):
    from backend.prereqai_eval.negative_controls import _pdf
    from backend.pipeline import ResearchPaperPipeline
    import os

    path = _pdf(["Training with SGD", "1 Introduction", "We train a neural network with SGD and backpropagation. SGD with momentum reduces the training loss.", "The learning rate of SGD is decayed.",
                 "2 Method", "We use stochastic gradient descent, a softmax output and cross-entropy loss; SGD converges."])
    try:
        names = [c.name for c in ResearchPaperPipeline().run(path).paper.concepts]
    finally:
        os.remove(path)
    assert "Gradient Descent" in names and "Backpropagation" in names
