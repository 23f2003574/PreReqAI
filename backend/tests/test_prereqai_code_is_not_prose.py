"""Code is not quoted as what a paper says (reported 26 Dec 2026): asked for the stacking model's accuracy, the tutor quoted a notebook's code cell ("X_test_predictions = np.empty(...) ...")."""
import pytest

from backend.evidence import figure_text

pytestmark = pytest.mark.prereqai


@pytest.mark.parametrize("sentence", [
    "X_test_predictions = np.empty((len(X_test), len(estimators)), dtype=object) for index, estimator in enumerate(estimators): X_test_predictions[:, index] = estimator.predict(X_test)",
    "y_pred = rnd_forest_blender.predict(X_test_predictions)",
    "import numpy as np import matplotlib.pyplot as plt",
])
def test_a_code_cell_is_not_prose(sentence):
    assert figure_text(sentence)


@pytest.mark.parametrize("sentence", [
    "A hard voting classifier just counts the votes of each classifier in the ensemble and picks the class that gets the most votes.",
    "The model is trained with a learning rate of 3e-4 = 0.0003 and a batch size of 32.",
    "We call the loss L(x) = f(x) - y for each example.",
])
def test_ordinary_sentences_are_still_prose(sentence):
    assert not figure_text(sentence)
