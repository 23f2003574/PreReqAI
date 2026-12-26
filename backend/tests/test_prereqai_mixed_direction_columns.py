"""A table whose caption gives two directions ranks each column its own way (reported 26 Dec 2026): "Accuracy (higher is better) and FID (lower is better)" made the lowest accuracy the best."""
import pytest

from backend.tutor.rule_based_tutor import _lower_is_better

pytestmark = pytest.mark.prereqai
BOTH = "Table 1: Accuracy (higher is better) and FID (lower is better)."


@pytest.mark.parametrize("column, caption, lower", [
    ("Accuracy", BOTH, False),
    ("FID", BOTH, True),
    ("Quality", "Table 1: Quality (higher is better) and Distance (lower is better).", False),
    ("Distance", "Table 1: Quality (higher is better) and Distance (lower is better).", True),
    ("CIFAR10", "Table 1: FID scores (lower is better).", True),
    ("MNLI", "Table 1: Accuracy of models trained with cross-entropy loss.", False),
    ("Quality \u2191", "Table 1: Quality \u2191 and Distance \u2193.", False),
])
def test_each_column_keeps_its_own_direction(column, caption, lower):
    assert _lower_is_better(column, caption) is lower
