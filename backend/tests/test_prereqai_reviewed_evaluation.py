"""The evaluation on human-reviewed labels, beside the provisional one. The reviewers here are SYNTHETIC (a temporary folder): they exercise the computation and are never the repository's record of human review."""
import json

import pytest

from backend.prereqai_eval import gate, review, reviewed_eval

pytestmark = pytest.mark.prereqai


def decide(label_set, folder, picks, names=("Reviewer One", "Reviewer Two"), flip=()):
    ids = {item["id"]: item for item in review.items(label_set)}
    for name in names:
        sheet = review.export_sheet(label_set)
        sheet["reviewer"] = {"name": name, "kind": "human"}
        sheet["reviewed_on"] = "2026-12-02"
        for row in sheet["items"]:
            if row["id"] in picks:
                want = picks[row["id"]]
                row["decision"] = want
        review.import_sheet(sheet, folder)
    return ids


@pytest.fixture(scope="module")
def papers():
    return gate._real_papers({"dpo", "mixtral", "chain-of-thought", "gqa", "mistral-7b", "constitutional-ai"})


def test_with_no_reviewed_item_every_metric_says_so_and_the_report_is_not_validation():
    result = reviewed_eval.report()
    assert result["real"] is True and result["reviewed_total"] == 0 and all(m["reviewed_items"] == 0 and m["note"] == "no reviewed items" for m in result["metrics"].values())
    assert reviewed_eval.render(result) == ["human-reviewed metrics: none (0 reviewed items); every score above is provisional, computed on AI-written labels"]


def test_the_gate_report_carries_the_human_reviewed_section_and_its_text():
    from backend.prereqai_eval import gate as g

    assert "reviewed_eval.report()" in __import__("inspect").getsource(g.run_gate) and "reviewed_eval.render" in __import__("inspect").getsource(g.render_gate)


def test_consensus_needs_two_agreeing_humans_and_keeps_provenance(tmp_path):
    decide("prerequisites", tmp_path, {"dpo|Reinforcement Learning": "needed"})
    found = review.consensus("prerequisites", tmp_path)
    assert list(found) == ["dpo|Reinforcement Learning"] and found["dpo|Reinforcement Learning"]["label"] == "needed" and found["dpo|Reinforcement Learning"]["ai_label"] == "needed"
    assert [name for name, kind, when in found["dpo|Reinforcement Learning"]["reviewers"]] == ["Reviewer One", "Reviewer Two"] and found["dpo|Reinforcement Learning"]["reviewers"][0][2] == "2026-12-02"
    assert review.consensus("prerequisites", tmp_path / "elsewhere") == {}


def test_reviewed_prerequisite_scores_follow_the_reviewed_labels_not_the_ai_labels(tmp_path, papers):
    predicted = {p.concept for p in papers["dpo"].prerequisites}
    hit = next(c for c in predicted if f"dpo|{c}" in {i["id"] for i in review.items("prerequisites")})
    miss = next(i["id"].split("|")[1] for i in review.items("prerequisites") if i["id"].startswith("dpo|") and i["id"].split("|")[1] not in predicted) if any(i["id"].startswith("dpo|") and i["id"].split("|")[1] not in predicted for i in review.items("prerequisites")) else None
    picks = {f"dpo|{hit}": "needed"}
    if miss:
        picks[f"dpo|{miss}"] = "needed"
    decide("prerequisites", tmp_path, picks)
    metric = reviewed_eval.prerequisites(papers, tmp_path)
    assert metric["reviewed_items"] == len(picks) and metric["recall_on_needed"]["n"] == len(picks) and metric["recall_on_needed"]["successes"] == 1 + 0 * bool(miss)
    flipped = tmp_path / "flipped"
    decide("prerequisites", flipped, {f"dpo|{hit}": "not_needed"})  # humans disagree with the AI label: the pipeline's recommendation is now a false positive
    other = reviewed_eval.prerequisites(papers, flipped)
    assert other["false_positive_rate_on_not_needed"]["value"] == 1.0 and other["recall_on_needed"]["n"] == 0 and other["recall_on_needed"]["value"] is None


def test_every_metric_has_a_sample_size_and_an_interval(tmp_path, papers):
    decide("prerequisites", tmp_path, {"dpo|Reinforcement Learning": "needed", "dpo|Probability": "needed"})
    metric = reviewed_eval.prerequisites(papers, tmp_path)["recall_on_needed"]
    assert metric["n"] == 2 and len(metric["interval"]) == 2 and metric["interval"][0] <= metric["value"] <= metric["interval"][1]


def test_reviewed_retrieval_scores_only_the_questions_the_humans_judged_valid(tmp_path, papers):
    from backend.prereqai_eval import retrieval_real as rr

    valid, invalid = rr.load()["questions"][0]["id"], rr.load()["questions"][1]["id"]
    decide("retrieval", tmp_path, {valid: "valid", invalid: "invalid"})
    metric = reviewed_eval.retrieval(papers, tmp_path)
    assert metric["reviewed_items"] == 2 and metric["recall_at_k"]["n"] == 1  # the question judged invalid is not scored


def test_reviewed_candidate_precision_counts_only_candidates_with_a_reviewed_label(tmp_path, papers):
    from backend.concepts import candidate_terms

    first = candidate_terms.find(papers["dpo"])[0]["term"]
    item_id = next(i["id"] for i in review.items("candidates") if i["id"].lower() == f"dpo|{first}".lower())
    decide("candidates", tmp_path, {item_id: "noise"})
    metric = reviewed_eval.candidates(papers, candidate_terms.find, tmp_path)
    assert metric["precision_of_reviewed_candidates"]["n"] == 1 and metric["precision_of_reviewed_candidates"]["value"] == 0.0


def test_a_report_from_another_folder_says_it_is_not_the_repositorys_record(tmp_path):
    decide("claims", tmp_path, {"claim-1s": "supported"})
    result = reviewed_eval.report(tmp_path)
    assert result["real"] is False and "NOT the repository's record" in result["source"] and result["reviewed_total"] == 1 and result["unscored"] == ["claims"]
    text = "\n".join(reviewed_eval.render(result))
    assert "NOT the repository's record" in text and "unscored (no per-item scorer): claims" in text
    assert json.dumps(result)  # serialisable for the gate's JSON output


def test_the_provisional_scores_of_the_gate_are_unchanged_by_this_section(gate_report):
    result = gate_report
    assert result["passed"], [(c["group"], c["metric"], c["value"], c["threshold"]) for c in result["checks"] if not c["passed"]]
    assert result["human_reviewed"]["reviewed_total"] == 0 and result["label_review"]["prerequisites"]["human_reviewed"] == 0
