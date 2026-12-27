"""Acceptance test for the survival-analysis concepts, written before they were added and separately from them: papers on survival analysis give them, everyday uses of the same words do not, and a paper whose main topic is unknown is not reported with high confidence."""
import os

import pytest

from backend import extraction_confidence
from backend.pipeline import ResearchPaperPipeline
from backend.prereqai_eval.negative_controls import _pdf

pytestmark = pytest.mark.prereqai

SURVIVAL = {"Survival Analysis", "Censoring", "Hazard Function", "Cox Proportional Hazards Model", "Partial Likelihood", "Concordance Index"}

PAPER = ["Deep Survival Models for Patient Risk", "Abstract", "We train a neural network for survival analysis and compare it with the Cox proportional hazards model.",
         "1 Introduction", "Survival analysis models the time until an event. Many patients are right-censored: the event is not observed.",
         "The hazard function gives the event rate at time t for a patient who has survived until then.",
         "2 Method", "The network is trained with gradient descent on the negative log partial likelihood of the Cox model.", "Censoring is assumed to be independent of the covariates.",
         "3 Results", "We report the concordance index (C-index) on three datasets with censored survival times."]

EVERYDAY = {
    "workplace": ["Workplace Hazards in Small Factories", "1 Introduction", "Hazards at work include noise and falls. Each hazard was scored by an inspector.", "A hazard function room was fitted with alarms, and the survival of small firms is discussed.",
                  "2 Method", "We visited forty factories and recorded every hazard on a form."],
    "censorship": ["Censoring the Press Before the War", "1 Introduction", "Censoring of newspapers was common. Editors were censored by the ministry each week.", "The survival of independent papers depended on their owners.", "2 Method", "We read the archive of censored articles."],
    "ecology": ["Seedling Survival After Drought", "1 Introduction", "Seedling survival fell in dry years. Survival of oak was higher than survival of pine.", "Fire is a hazard for young trees.", "2 Method", "We counted living seedlings in each plot every spring."],
    "insurance": ["Moral Hazard in Crop Insurance", "1 Introduction", "Moral hazard arises when insured farmers take more risk. The hazard is larger for small farms.", "The survival of the scheme depends on premiums.", "2 Method", "We interviewed farmers about their claims."],
}

UNKNOWN = ["Surface Codes for Fault-Tolerant Qubits", "Abstract", "We study quantum error correction with surface codes and train a decoder with gradient descent.",
           "1 Introduction", "Quantum error correction protects logical qubits. Quantum error correction with surface codes needs many physical qubits.",
           "Stabilizer measurements reveal errors in surface codes. The stabilizer formalism describes surface codes.",
           "2 Method", "We simulate surface codes with depolarizing noise and decode each stabilizer syndrome.", "3 Results", "Quantum error correction lowers the logical error rate of surface codes."]


def _run(lines):
    path = _pdf(lines)
    try:
        return ResearchPaperPipeline().run(path).paper
    finally:
        os.remove(path)


@pytest.fixture(scope="module")
def survival_paper():
    return _run(PAPER)


def test_a_survival_paper_gives_every_survival_concept(survival_paper):
    assert SURVIVAL - {c.name for c in survival_paper.concepts} == set()


def test_the_cox_model_brings_its_foundations(survival_paper):
    needed = {p.concept for p in survival_paper.prerequisites} | {c.name for c in survival_paper.concepts}
    assert {"Probability", "Maximum Likelihood Estimation"} <= needed


@pytest.mark.parametrize("name", sorted(EVERYDAY))
def test_everyday_words_give_no_survival_concept(name):
    assert SURVIVAL & {c.name for c in _run(EVERYDAY[name]).concepts} == set()


def _main_topic(paper):
    """The status of the "main_topic" signal: whether the subject the paper repeats most is one the registry knows."""
    statuses = [s["status"] for s in extraction_confidence.assess(paper)["signals"] if s["name"] == "main_topic"]
    assert len(statuses) == 1, "extraction_confidence.assess has no main_topic signal"
    return statuses[0]


def test_an_unknown_main_topic_is_flagged_and_lowers_the_confidence():
    paper = _run(UNKNOWN)
    assert _main_topic(paper) != "ok"
    assert extraction_confidence.assess(paper)["level"] != "high"


def test_a_known_main_topic_is_not_flagged(survival_paper):
    assert _main_topic(survival_paper) == "ok"
