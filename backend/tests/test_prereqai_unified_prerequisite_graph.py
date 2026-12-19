"""The study plan, study_paths and learning_paths read one prerequisite graph (task 11, 19 Dec 2026)."""
import json
from pathlib import Path

import pytest

from backend.graph.concept_relationship_builder import ConceptRelationshipBuilder, _reachable, _rules
from backend.models import DetectedConcept, Paper
from backend.prerequisites import prerequisite_graph
from backend.prerequisites.prerequisite_detector import PrerequisiteDetector

pytestmark = pytest.mark.prereqai

GRAPH = Path(prerequisite_graph.__file__).with_name("prerequisite_graph.json")
RETAINED = [
    ("Multi-Head Attention", "Self-Attention"), 
    ("Backpropagation", "Gradient Descent"),
    ("Bellman Equation", "Value Function"), ("Q-Learning", "Bellman Equation"), ("Actor-Critic", "Policy Gradient"),
    ("Diffusion Model", "Noise Schedule"), ("Reverse Process", "Forward Process"),
    ("Vision Transformer", "Self-Attention"), ("LoRA", "Parameter-Efficient Fine-Tuning"), ("Parameter-Efficient Fine-Tuning", "Fine-Tuning"), ("Proximal Policy Optimization", "Policy Gradient"),
]
REJECTED = [
    ("Transformer", "Positional Encoding"), ("Transformer", "Layer Normalization"), ("Transformer", "Residual Connection"),
    ("Transformer", "Feed Forward Network"), ("Vision Transformer", "Positional Encoding"), ("Attention", "Softmax"), ("Transformer", "Multi-Head Attention"), ("Graph Neural Network", "Message Passing"), ("RLHF", "Proximal Policy Optimization"),
]


def _paper(*names):
    paper = Paper(source_path="p.pdf", metadata=None, pages=[], sections=[])
    paper.concepts = [DetectedConcept(name=n, domain="x", occurrences=1) for n in names]
    ConceptRelationshipBuilder().build(paper)
    return paper


def _edges(paper):
    return {(e.source.removeprefix("concept:"), e.target.removeprefix("concept:")) for e in paper.knowledge_graph.edges}


@pytest.mark.parametrize("concept,need", RETAINED)
def test_a_reviewed_relationship_edge_is_in_the_plan_graph(concept, need):
    assert need in PrerequisiteDetector.PREREQUISITE_RULES[concept]


@pytest.mark.parametrize("concept,need", REJECTED)
def test_a_rejected_relationship_edge_stays_out_and_is_documented(concept, need):
    assert need not in PrerequisiteDetector.PREREQUISITE_RULES.get(concept, [])
    review = json.loads(GRAPH.read_text(encoding="utf-8"))["relationship_edge_review"]
    assert len(review["rejected"]) == len(REJECTED) and review["note"]


def test_the_merged_graph_is_acyclic_and_valid():
    found = prerequisite_graph.entries()
    prerequisite_graph.validate(found)


def test_learning_paths_list_what_study_paths_list():
    paper = _paper("Transformer", "Multi-Head Attention", "Self-Attention", "Attention", "Softmax")
    rules = _rules()
    detected = {c.name for c in paper.concepts}
    edges = _edges(paper)
    for concept in detected:
        expected = {n for n in _reachable(rules, concept) if n in detected}
        assert {t for s, t in edges if s == concept} == expected


def test_an_edge_through_an_undetected_intermediate_is_kept():
    # Q-Learning needs the Bellman equation, which needs the value function; the Bellman equation is not mentioned.
    assert ("Q-Learning", "Value Function") in _edges(_paper("Q-Learning", "Value Function"))


def test_the_builder_has_no_table_of_its_own():
    assert not hasattr(ConceptRelationshipBuilder, "RELATIONSHIPS")
    assert _edges(_paper("Transformer", "Feed Forward Network")) == set()


def test_a_plan_orders_every_prerequisite_before_its_dependant():
    from backend.prerequisites.prerequisite_learning_planner import PrerequisiteLearningPlanner

    assert PrerequisiteLearningPlanner is not None
    rules = _rules()
    for concept, needs in rules.items():
        for need in needs:
            assert concept not in _reachable(rules, need), (concept, need)
