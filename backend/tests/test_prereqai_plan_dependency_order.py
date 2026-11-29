import copy
import logging

import pytest
from types import SimpleNamespace as NS

from backend.concepts.concept_registry import ConceptRegistry
from backend.models import LearningStep
from backend.prereqai_eval import gate
from backend.prerequisites.prerequisite_learning_planner import PrerequisiteLearningPlanner as Planner
from backend.reporting.learning_report_generator import LearningReportGenerator
from backend.resources.learning_resource_recommender import LearningResourceRecommender as Recommender

pytestmark = pytest.mark.prereqai
IDS = ["chain-of-thought", "constitutional-ai", "dpo", "gqa", "mistral-7b", "mixtral"]


def _paper(names):
    return NS(learning_plan=[], missing_prerequisites=[NS(concept=n, satisfied=False) for n in names])


@pytest.mark.parametrize("names", [["Large Language Model", "Neural Networks", "Calculus"], ["Reinforcement Learning from Human Feedback", "Reinforcement Learning", "Probability", "Markov Decision Process"],
                                   ["Diffusion Model", "Score Matching", "Stochastic Processes", "Probability"], ["Large Language Model", "Fine-Tuning", "Transformer", "Attention", "Linear Algebra"]])
def test_every_step_comes_after_everything_it_builds_on(names):
    plan = Planner().generate(_paper(names)).learning_plan
    position = {step.concept: step.order for step in plan}
    assert sorted(position) == sorted(names) and sorted(position.values()) == list(range(1, len(names) + 1))
    needs = Planner._needs()
    for step in plan:
        for earlier in Planner._closure(step.concept, needs) & set(position):
            assert position[earlier] < step.order, (earlier, step.concept)
        assert all(position[a] < step.order for a in step.after)


def test_every_registry_concept_has_hours_and_a_curated_link_and_the_hours_source_is_stated():
    for concept in ConceptRegistry().all():
        assert Recommender.for_concept(concept.name), concept.name
        hours, source = Planner._hours_and_source(concept.name, Planner._needs())
        assert hours > 0 and source in ("curated", "resource")


def test_an_unknown_concept_keeps_the_logged_placeholder_and_a_known_one_gets_a_stated_estimate(caplog, monkeypatch):
    with caplog.at_level(logging.INFO, logger="prereqai.planner"):
        plan = Planner().generate(_paper(["Probability", "Not A Real Concept"])).learning_plan
    step = next(s for s in plan if s.concept == "Not A Real Concept")
    assert step.hours_source == "estimated" and step.estimated_hours == Planner.FALLBACK_HOURS and "Not A Real Concept" in caplog.text
    monkeypatch.setattr(Recommender, "CONCEPT_RESOURCES", {})  # a registry concept with no curated link and no hours: a depth-based estimate, said to be one
    hours, source = Planner._hours_and_source("Reinforcement Learning from Human Feedback", Planner._needs())
    assert source == "estimated" and Planner.FALLBACK_HOURS <= hours <= 9.0


@pytest.fixture(scope="module")
def papers():
    return gate._real_papers(IDS)


@pytest.mark.parametrize("paper_id", IDS)
def test_all_reported_prerequisites_are_accounted_for_and_each_step_has_a_resource(papers, paper_id, caplog):
    paper = copy.deepcopy(papers[paper_id])  # the analysed papers are shared by other test files in this process
    report = LearningReportGenerator().generate(paper)
    coverage = {c["concept"]: c["disposition"] for c in report["plan_coverage"]}
    assert set(coverage) == {p.concept for p in paper.prerequisites} and "not_planned" not in coverage.values()
    plan = [s["concept"] for s in report["learning_plan"]]
    assert plan == [c for c, d in coverage.items() if d == "study_step"] or set(plan) == {c for c, d in coverage.items() if d == "study_step"}
    assert [r["concept"] for r in report["study_roadmap"]] == plan  # a resource for every step: nothing is dropped from the roadmap
    assert all(s["hours_source"] in ("curated", "resource") for s in report["learning_plan"])


def test_dpo_covered_prerequisites_are_reported_as_such_with_the_reason(papers):
    report = LearningReportGenerator().generate(copy.deepcopy(papers["dpo"]))
    covered = {c["concept"]: c for c in report["plan_coverage"] if c["disposition"] == "covered_by_paper"}
    assert {"Proximal Policy Optimization", "Bradley-Terry Model", "Reinforcement Learning"} <= set(covered) and all(c["reason"] for c in covered.values())
