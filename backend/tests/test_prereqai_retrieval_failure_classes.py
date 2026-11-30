"""Retrieval misses are classified by what really limits them: both searches always run and are fused, so no miss is blamed on one search crowding out the other, and a fusion that loses a passage a search ranked well is a gate failure."""
import pytest

from backend import retrieval
from backend.prereqai_eval import gate, retrieval_real
from backend.session import session_manager
from backend.platform import platform

pytestmark = pytest.mark.prereqai


@pytest.fixture(scope="module")
def papers():
    data = retrieval_real.load()
    paths = retrieval_real.pdf_paths(sorted({q["paper"] for q in data["questions"]}))
    return {pid: session_manager.get(platform.analyze(path)["session_id"]).paper for pid, path in paths.items()}


def test_the_class_list_names_no_crowding_and_names_the_measured_causes():
    assert "lexical_crowding" not in retrieval_real.FAILURE_CLASSES and "ranking" not in retrieval_real.FAILURE_CLASSES
    assert {"fusion_loss", "ranked_below_k", "not_retrieved"} <= set(retrieval_real.FAILURE_CLASSES)


def test_hybrid_search_consults_both_searches_whatever_the_lexical_search_returns(papers, monkeypatch):
    calls = []
    real_bm25 = retrieval.bm25_search
    monkeypatch.setattr(retrieval, "bm25_search", lambda *a, **k: calls.append(1) or real_bm25(*a, **k))
    paper = papers["dpo"]
    from backend.tutor.grounding import search_evidence

    assert len(list(search_evidence(paper, "What is the DPO loss for preference data?", 20))) >= retrieval.MIN_LEXICAL  # the lexical search alone returns plenty
    retrieval.hybrid_search(paper, "What is the DPO loss for preference data?", 5)
    assert calls  # BM25 ran anyway


def test_no_measured_miss_is_lost_by_the_fusion_and_the_old_class_is_gone(papers):
    rows = retrieval_real.classify_failures(papers)
    summary = retrieval_real.failure_summary(rows)
    assert summary["fusion_loss"] == 0 and sum(summary.values()) == len(rows) and set(summary) == set(retrieval_real.FAILURE_CLASSES)
    assert not any(r["class"] == "evidence_absent" for r in rows)


def test_ranked_below_k_misses_name_the_search_and_the_rank_that_finds_the_gold(papers):
    rows = [r for r in retrieval_real.classify_failures(papers) if r["class"] == "ranked_below_k"]
    assert rows and all(("bm25" in r["detail"] or "lexical" in r["detail"]) and "below the first 5" in r["detail"] for r in rows)


def test_a_fusion_that_drops_a_well_ranked_passage_is_classified_as_fusion_loss(papers, monkeypatch):
    question = next(q for q in retrieval_real.load()["questions"] if q["paper"] == "gqa")
    # a search that returns nothing for the fused list although the BM25 search finds the gold sentence on its own
    monkeypatch.setattr(retrieval_real, "_single_ranks", lambda paper, q: {"bm25": 2})
    data = {"questions": [question]}
    custom = retrieval_real.classify_failures({"gqa": papers["gqa"]}, data, search=lambda paper, text, limit: [])
    assert custom and custom[0]["class"] != "fusion_loss"  # a search passed in is not decomposed: the single-search ranks are only read for the real hybrid search
    monkeypatch.setattr(retrieval, "hybrid_search", lambda paper, text, limit: [])
    lost = retrieval_real.classify_failures({"gqa": papers["gqa"]}, data)
    assert [r["class"] for r in lost] == ["fusion_loss"] and "bm25" in lost[0]["detail"]


def test_the_gate_holds_no_fusion_loss_and_names_the_lost_question_when_it_fails(papers, monkeypatch):
    floors = {"no_fusion_loss": 1.0}
    data = retrieval_real.load()
    checks = []
    gate.real_retrieval_checks(checks, {**floors, "questions": 30}, searches=None)
    row = next(c for c in checks if c["metric"] == "no_fusion_loss")
    assert row["passed"] and row["value"] == 1.0
    monkeypatch.setattr(retrieval_real, "classify_failures", lambda *a, **k: [{"class": "fusion_loss", "paper": "dpo", "question": "q?"}])
    checks = []
    gate.real_retrieval_checks(checks, floors, searches=None)
    row = next(c for c in checks if c["metric"] == "no_fusion_loss")
    assert not row["passed"] and "dpo: q?" in row["detail"] and data["questions"]


def test_hybrid_retrieval_holds_the_measured_recall_and_mrr(papers):
    report = retrieval_real.evaluate(papers)["systems"]["hybrid"]
    assert round(report["recall_at_k"], 3) >= 0.806 - 0.001 and round(report["mrr"], 3) >= 0.640  # the measured scores of 29 November: not lowered
