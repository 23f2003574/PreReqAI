"""A classic method a paper applies (DeepSurv's Cox model) is background for a newcomer even when the title names it and the paper recaps it; newer concepts keep the old rules."""
import pytest

from backend.concepts.ml_expansion import ESTABLISHED
from backend.pipeline import ResearchPaperPipeline
from backend.prereqai_eval.negative_controls import _pdf

pytestmark = pytest.mark.prereqai

LINES = ["A Cox Proportional Hazards Neural Network", "Abstract", "We present a neural network that extends the Cox proportional hazards model for survival analysis.",
         "1 Introduction", "Survival analysis models the time until an event. The Cox proportional hazards model is a model of the hazard function.", "The Cox proportional hazards model is fitted by the partial likelihood.",
         "2 Background", "The hazard function is the event rate at time t. The Cox proportional hazards model scales a baseline hazard. Survival analysis handles censored data.",
         "The concordance index scores the ordering of risks. The Cox proportional hazards model assumes proportional hazards.", "3 Method", "We fit the Cox proportional hazards model with gradient descent."]


def test_the_established_set_is_the_survival_concepts():
    assert ESTABLISHED == {"Survival Analysis", "Censoring", "Hazard Function", "Cox Proportional Hazards Model", "Partial Likelihood", "Concordance Index"}


def test_a_classic_method_in_the_title_is_still_a_plan_step():
    import os

    path = _pdf(LINES)
    try:
        paper = ResearchPaperPipeline().run(path).paper
    finally:
        os.remove(path)
    steps = {s.concept for s in paper.learning_plan}
    assert "Cox Proportional Hazards Model" in steps and "Survival Analysis" in steps
    assert paper.concept_roles["Cox Proportional Hazards Model"]["role"] == "background"
