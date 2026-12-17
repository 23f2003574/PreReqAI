"""Reciprocal-rank fusion never drops a search's own first passage (corrective for the 17 Dec gate run after task 7): once the DPO/CoT first pages were read in order, the
lexical search ranked the Chain-of-Thought abstract's definition first while the fused list lost it, and the gate's no_fusion_loss check failed."""
import pytest

from backend import retrieval

pytestmark = pytest.mark.prereqai


def test_a_leader_takes_the_lowest_fused_slot_and_the_rest_keep_their_order():
    assert retrieval._keep_leaders(["a", "b", "c", "d", "e"], ["a", "x"], 4) == ["a", "b", "c", "x", "d", "e"]
    assert retrieval._keep_leaders(["a", "b", "c", "d"], ["c", "b"], 3) == ["a", "b", "c", "d"]  # already there: unchanged
    assert retrieval._keep_leaders(["a", "b"], ["x", "y"], 4) == ["a", "b", "x", "y"]
    assert retrieval._keep_leaders(["a", "b", "c"], ["x", "y"], 2) == ["y", "x", "a", "b", "c"]  # both leaders fill a two-passage list


def test_the_gate_reports_no_fusion_loss_on_the_real_questions():
    from backend.prereqai_eval import gate, retrieval_real

    data = retrieval_real.load()
    papers = gate._real_papers({q["paper"] for q in data["questions"]})
    assert [row["question"] for row in retrieval_real.classify_failures(papers, data) if row["class"] == "fusion_loss"] == []
