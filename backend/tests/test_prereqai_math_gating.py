from types import SimpleNamespace as NS

import pytest

from backend.prereqai_eval import gate, prerequisite_eval
from backend.prerequisites import math_gating

pytestmark = pytest.mark.prereqai
IDS = ["chain-of-thought", "constitutional-ai", "dpo", "gqa", "mistral-7b", "mixtral"]


def _paper(equations=()):
    return NS(equations=[NS(expression=e, equation_id=i) for i, e in enumerate(equations)], paragraphs=[])


def test_short_texts_are_not_gated():
    needed = {"Calculus": ["Fine-Tuning"]}
    assert math_gating.gate(_paper(), needed, {}, full_paper=False) == [] and "Calculus" in needed


def test_a_full_paper_without_use_loses_the_subject_and_says_why(monkeypatch):
    monkeypatch.setattr(math_gating, "use_evidence", lambda paper, subject: (0, 0))
    needed = {"Calculus": ["Fine-Tuning"], "Neural Networks": ["Fine-Tuning"]}
    dropped = math_gating.gate(_paper(), needed, {}, full_paper=True)
    assert list(needed) == ["Neural Networks"] and dropped[0]["concept"] == "Calculus" and "no use of Calculus" in dropped[0]["reason"]


def test_mentions_and_equations_both_count_toward_the_threshold(monkeypatch):
    monkeypatch.setattr(math_gating, "use_evidence", lambda paper, subject: (1, 2))
    needed = {"Probability": ["Reward Model"]}
    assert math_gating.gate(_paper(), needed, {}, full_paper=True) == [] and "Probability" in needed
    monkeypatch.setattr(math_gating, "use_evidence", lambda paper, subject: (1, 1))
    assert math_gating.gate(_paper(), needed, {}, full_paper=True)


def test_linear_algebra_is_kept_for_a_paper_built_on_an_attention_variant(monkeypatch):
    monkeypatch.setattr(math_gating, "use_evidence", lambda paper, subject: (0, 0))
    roles = {"Grouped-Query Attention": {"role": "contribution", "mentions": 2}}
    needed = {"Linear Algebra": ["Grouped-Query Attention"]}
    assert math_gating.gate(_paper(), needed, roles, full_paper=True) == []
    needed = {"Linear Algebra": ["Large Language Model"]}
    assert math_gating.gate(_paper(), needed, {"Large Language Model": {"role": "contribution", "mentions": 50}}, full_paper=True)


@pytest.fixture(scope="module")
def papers():
    return gate._real_papers(IDS)


def test_a_prompting_paper_is_not_given_the_three_universal_subjects(papers):
    names = {p.concept for p in papers["chain-of-thought"].prerequisites}
    assert not names & {"Calculus"} and {g["concept"] for g in papers["chain-of-thought"].gated_prerequisites} >= {"Calculus"}


@pytest.mark.parametrize("paper_id,subjects", [("dpo", {"Probability", "Calculus", "Information Theory", "Optimization"}), ("gqa", {"Linear Algebra"}),
                                               ("mixtral", {"Linear Algebra"}), ("mistral-7b", {"Linear Algebra"})])
def test_papers_that_use_the_mathematics_keep_it(papers, paper_id, subjects):
    assert subjects <= {p.concept for p in papers[paper_id].prerequisites}


def test_six_paper_precision_and_recall_meet_the_new_floors(papers):
    report = prerequisite_eval.evaluate(papers)
    assert report["precision"] >= 0.60 and report["recall"] >= 0.65, report
