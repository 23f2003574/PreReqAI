"""Questions of one paper are correlated: the gate reports paper counts, an effective sample size and a paper-level interval, and the independent-item Wilson interval is shown to undercover when papers differ."""
import random

import pytest

from backend.prereqai_eval import uncertainty as u

pytestmark = pytest.mark.prereqai


def test_independent_papers_have_no_design_effect():
    stats = u.cluster_stats([(3, 6)] * 6)
    assert stats["rho"] == 0.0 and stats["design_effect"] == 1.0 and stats["effective_n"] == 36


def test_papers_that_differ_strongly_make_items_worth_fewer():
    stats = u.cluster_stats([(6, 6), (0, 6), (6, 6), (0, 6), (6, 6), (0, 6)])
    assert stats["rho"] == 1.0 and stats["design_effect"] == 6.0 and stats["effective_n"] == 6.0 and stats["clusters"] == 6 and stats["n"] == 36


def test_a_single_paper_has_no_estimable_correlation_and_says_so():
    assert u.cluster_stats([(4, 6)]) is None and u.cluster_bootstrap_interval([(4, 6)]) is None
    check = {"group": "retrieval_real", "metric": "m", "value": 0.67, "threshold": 0.5}
    u.annotate([check], {("retrieval_real", "m"): 6}, clusters={("retrieval_real", "m"): [(4, 6)]})
    assert check["uncertainty"]["low_power"] and any("one paper only" in r for r in check["uncertainty"]["low_power_reasons"])


def test_the_paper_level_interval_is_deterministic_and_wider_than_the_item_interval_when_papers_differ():
    papers = [(6, 6), (1, 6), (5, 6), (2, 6), (6, 6), (0, 6)]
    first, second = u.cluster_bootstrap_interval(papers), u.cluster_bootstrap_interval(papers)
    assert first == second
    wilson = u.wilson_interval(sum(a for a, _ in papers), 36)
    assert first[1] - first[0] > wilson[1] - wilson[0]


def test_wilson_undercovers_and_the_cluster_interval_does_better_on_simulated_correlated_papers():
    rng, truth, miss_wilson, miss_cluster, trials = random.Random(5), 0.5, 0, 0, 300
    for _ in range(trials):
        papers = []
        for _ in range(6):
            p = min(1, max(0, rng.gauss(truth, 0.3)))  # each paper has its own success rate
            papers.append((sum(rng.random() < p for _ in range(6)), 6))
        w = u.wilson_interval(sum(a for a, _ in papers), 36)
        c = u.cluster_bootstrap_interval(papers, seed=rng.randrange(10**6), resamples=300)
        miss_wilson += not (w[0] <= truth <= w[1])
        miss_cluster += not (c[0] <= truth <= c[1])
    assert miss_wilson / trials > 0.08 and miss_cluster < miss_wilson  # nominal 5%: items treated as independent miss clearly more often


def test_annotate_reports_clusters_effective_size_and_flags_low_power():
    check = {"group": "retrieval_real", "metric": "hybrid_recall_at_k", "value": 0.8, "threshold": 0.5}
    u.annotate([check], {("retrieval_real", "hybrid_recall_at_k"): 36}, clusters={("retrieval_real", "hybrid_recall_at_k"): [(6, 6), (1, 6), (5, 6), (2, 6), (6, 6), (0, 6)]})
    entry = check["uncertainty"]
    assert entry["clusters"] == 6 and entry["effective_n"] < 36 and "cluster_bootstrap" in entry
    assert entry["low_power"] and any("independent ones" in r for r in entry["low_power_reasons"])
    assert entry["low"] <= entry["cluster_bootstrap"][0] and entry["high"] >= entry["cluster_bootstrap"][1]


def test_the_gate_report_carries_paper_clusters_for_the_real_paper_scores():
    from backend.prereqai_eval import gate

    report = gate.run_gate()
    rows = {(c["group"], c["metric"]): c["uncertainty"] for c in report["checks"]}
    for key in (("retrieval_real", "hybrid_recall_at_k"), ("prerequisites_real", "precision"), ("prerequisites_real", "recall")):
        assert rows[key]["clusters"] == 6 and rows[key]["effective_n"] < rows[key]["n"]
