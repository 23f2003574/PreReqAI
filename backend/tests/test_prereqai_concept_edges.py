import pytest

from backend.prereqai_eval import gate, prerequisite_eval
from backend.prerequisites import math_gating, prerequisite_graph as graph

pytestmark = pytest.mark.prereqai
IDS = ["chain-of-thought", "constitutional-ai", "dpo", "gqa", "mistral-7b", "mixtral"]


def _concept_edges():
    return [e for e in graph.load() if e.get("edge_sources")]


def test_the_graph_with_its_concept_edges_is_valid_and_acyclic():
    assert graph.validate(graph.entries()) == []
    rules = graph.rules()
    assert "Softmax" in rules["Mixture of Experts"] and "Large Language Model" in rules["Chain-of-Thought"]


def test_a_cycle_through_a_concept_edge_is_reported():
    found = graph.entries()
    next(e for e in found if e["concept"] == "Large Language Model")["needs"].append("Chain-of-Thought")
    assert any("cycle" in problem for problem in graph.validate(found))


def test_every_concept_edge_has_its_own_provenance_and_no_edge_is_universal():
    edges = _concept_edges()
    assert len(edges) >= 6
    for entry in edges:
        for need, source in entry["edge_sources"].items():
            assert source["rationale"] and source["source"] and source["kind"] == "curated" and source["edge"] == "concept"
            assert need not in math_gating.MATH_SUBJECTS and need in entry["needs"]
            assert graph.provenance(entry["concept"], need)["rationale"] == source["rationale"]


def test_edges_into_marks_the_edge_kind():
    found = graph.edges_into(["Chain-of-Thought"], "Large Language Model")
    assert found and found[0]["edge"] == "concept"
    assert all(e["edge"] == "subject" for e in graph.edges_into(["Large Language Model"], "Neural Networks"))


@pytest.fixture(scope="module")
def papers():
    return gate._real_papers(IDS)


@pytest.mark.parametrize("paper_id,expected", [("chain-of-thought", {"Large Language Model"}), ("mixtral", {"Softmax"}), ("dpo", {"Reinforcement Learning from Human Feedback"}),
                                               ("constitutional-ai", {"Reinforcement Learning from Human Feedback", "Supervised Fine-Tuning", "Large Language Model"})])
def test_concept_level_prerequisites_that_were_missed_are_now_found(papers, paper_id, expected):
    assert expected <= {p.concept for p in papers[paper_id].prerequisites}


def test_a_brief_mention_does_not_pull_in_concept_prerequisites(papers):
    names = {p.concept for p in papers["mixtral"].prerequisites}
    assert "Bradley-Terry Model" not in names  # Direct Preference Optimization is named three times in Mixtral


def test_recall_and_precision_floors_after_the_concept_edges(papers):
    report = prerequisite_eval.evaluate(papers)
    assert report["recall"] >= 0.80 and report["precision"] >= 0.658, report


def test_a_concept_reached_only_through_an_edge_does_not_pull_in_its_own_prerequisites(papers):
    # Chain-of-Thought -> Large Language Model must not drag in Large Language Model's subjects when the paper shows no use of them
    assert not {"Statistics", "Stochastic Processes"} & {p.concept for p in papers["chain-of-thought"].prerequisites}
