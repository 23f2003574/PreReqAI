"""A false K-Means (reported 26 Dec 2026): DeepSurv says "k-means cross validation (k = 3)", which names the validation scheme; K-Means Clustering was reported as a concept of the paper.
Cross-Validation is, and a real clustering mention is still K-Means."""
import pytest

from backend.concepts.rule_based_concept_detector import normalise_text

pytestmark = pytest.mark.prereqai


def test_k_means_cross_validation_is_k_fold_cross_validation():
    assert "k-fold cross validation" in normalise_text("We use k-means cross validation (k = 3).")
    assert "k-fold cross-validation" in normalise_text("K means cross-validation was used.")


def test_clustering_with_k_means_is_untouched():
    assert normalise_text("We cluster the data with k-means and k-means++.") == "we cluster the data with k-means and k-means++."
