"""Decision Tree, Random Forest and Value Function are also an epidemiologist's, a forester's and an economist's words: a bare mention counts only with machine-learning context of its own."""
import os

import pytest

from backend.pipeline import ResearchPaperPipeline
from backend.prereqai_eval.negative_controls import _pdf

pytestmark = pytest.mark.prereqai
HOMONYMS = {"Decision Tree", "Random Forest", "Value Function"}


def _concepts(*body):
    path = _pdf(["A Title About Things", "1 Introduction", *body])
    try:
        return {c.name for c in ResearchPaperPipeline().run(path).paper.concepts}
    finally:
        os.remove(path)


def test_the_three_homonyms_without_machine_learning_context_are_not_concepts():
    text = ["A decision tree of clinical rules triages patients. The decision tree has four branches and a random sample of clinics was used.", "A random forest plot is a sample of woodland. Each random forest plot covers one hectare.",
            "The value function of a household gives lifetime utility. The value function is solved by dynamic programming. Policy gradient between regions is a rate of change."]
    assert not HOMONYMS & _concepts(*text)


def test_the_same_words_with_their_own_machine_learning_context_still_count():
    found = _concepts("We train a decision tree classifier on labelled training data with gini impurity features and bagging.", "A random forest is an ensemble of decision trees trained on the features of the training set to reduce overfitting.",
                      "In reinforcement learning the value function estimates the expected reward of an agent following a policy, as in q-learning and the Bellman equation.")
    assert HOMONYMS <= found
