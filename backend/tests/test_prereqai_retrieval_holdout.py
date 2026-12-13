"""The Chain-of-Thought hold-out questions: retrieval measured on questions nobody tuned against, with its sample size and uncertainty. The questions are AI-written and not human-reviewed; 12 questions give a wide interval."""
import json

import pytest

from backend.prereqai_eval import gate, retrieval_real as rr

pytestmark = pytest.mark.prereqai


@pytest.fixture(scope="module")
def held():
    return rr.evaluate_holdout()


def test_the_holdout_questions_are_new_distinct_and_their_gold_phrases_are_in_the_paper():
    holdout = rr.load(rr.COT_HOLDOUT)
    others = {q["id"] for path in (rr.QUESTIONS, rr.BLINDED_QUESTIONS) for q in rr.load(path)["questions"]}
    questions = {q["question"] for path in (rr.QUESTIONS, rr.BLINDED_QUESTIONS) for q in rr.load(path)["questions"]}
    assert len(holdout["questions"]) == 12 and not others & {q["id"] for q in holdout["questions"]} and not questions & {q["question"] for q in holdout["questions"]}
    assert holdout["status"] == "ai_written_unreviewed" and "never adjusted" in holdout["provenance"] and {q["paper"] for q in holdout["questions"]} == {"chain-of-thought"}
    from backend.evidence import quotable_sentences

    paper = gate._real_papers({"chain-of-thought"})["chain-of-thought"]
    sentences = [rr.key(c[4]) for c in quotable_sentences(paper)]
    assert all(any(rr.key(q["gold"]) in s for s in sentences) for q in holdout["questions"])


def test_hybrid_retrieval_reaches_the_floor_on_untuned_questions_and_beats_the_lexical_search(held):
    hybrid, lexical = held["systems"]["hybrid"], held["systems"]["lexical"]
    assert held["questions"] == 12 and hybrid["recall_at_k"] >= 0.5 and hybrid["recall_at_k"] > lexical["recall_at_k"]
    assert hybrid["quotations_verified"] == 1.0 and lexical["quotations_verified"] == 1.0


def test_the_report_carries_the_sample_size_and_a_wide_interval(held):
    low, high = held["systems"]["hybrid"]["recall_interval"]
    assert low < held["systems"]["hybrid"]["recall_at_k"] < high and high - low > 0.3  # twelve questions cannot pin a recall down: the report says so


def test_every_miss_is_classified_with_a_known_reason(held):
    assert len(held["misses"]) == round((1 - held["systems"]["hybrid"]["recall_at_k"]) * held["questions"])
    assert all(m["class"] in rr.FAILURE_CLASSES and m["detail"] for m in held["misses"])


def test_the_gate_holds_the_floor_and_names_the_sample_size(gate_report):
    report = gate_report
    checks = {(c["group"], c["metric"]): c for c in report["checks"]}
    assert checks[("retrieval_real", "cot_holdout_hybrid_recall_at_k")]["passed"], gate.failed_checks(report)
    assert checks[("retrieval_real", "cot_holdout_quotations_verified")]["value"] == 1.0
    assert json.loads(open(gate.THRESHOLDS if hasattr(gate, "THRESHOLDS") else gate.__file__.replace("gate.py", "thresholds.json")).read())["retrieval_real"]["cot_holdout_hybrid_recall_at_k"] == 0.5
