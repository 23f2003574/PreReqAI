"""The review workflow for the AI-written label sets. The reviewers here are SYNTHETIC: these tests show that the mechanism works, and are not human validation of any label."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from backend.prereqai_eval import review

pytestmark = pytest.mark.prereqai
ROOT = Path(__file__).resolve().parents[2]
SETS = sorted(review.LABEL_SETS)
MISCONCEPTIONS = len(review.items("misconceptions"))


def filled(label_set, name, kind="human", decide=None, only=None):
    sheet = review.export_sheet(label_set)
    sheet["reviewer"] = {"name": name, "kind": kind}
    sheet["reviewed_on"] = "2026-12-02"
    truth = {item["id"]: item["ai_label"] for item in review.items(label_set)}
    for row in sheet["items"]:
        if only is None or row["id"] in only:
            row["decision"] = (decide or (lambda r, t: t))(row, truth[row["id"]])
    return sheet


def other(row, label):
    return next(choice for choice in row["choices"] if choice != label)


def test_all_six_label_sets_are_supported_with_unique_ids_and_the_expected_sizes():
    assert SETS == ["candidates", "claims", "equations", "misconceptions", "prerequisites", "quiz", "retrieval"]
    sizes = {name: len(review.items(name)) for name in SETS}
    assert sizes == {"candidates": 180, "claims": 46, "equations": 64, "misconceptions": MISCONCEPTIONS, "prerequisites": 37 + 3 * 6, "quiz": 449, "retrieval": 72}  # 10 Medium questions added 23 Dec 2026
    for name in SETS:
        assert all(item["ai_label"] in item["choices"] for item in review.items(name))


@pytest.mark.parametrize("label_set", SETS)
def test_the_exported_sheet_is_blind_and_the_revealed_one_is_marked_not_blind(label_set):
    blind, open_sheet = review.export_sheet(label_set), review.export_sheet(label_set, reveal_ai=True)
    assert blind["blind"] is True and not any("ai_label" in row for row in blind["items"]) and "ai_label" not in json.dumps(blind)
    assert open_sheet["blind"] is False and all(row["ai_label"] in row["choices"] for row in open_sheet["items"])
    assert all(row["decision"] is None and row["context"] for row in blind["items"])


@pytest.mark.parametrize("label_set", SETS)
def test_export_import_round_trip_records_reviewer_kind_date_and_the_untouched_ai_label(label_set, tmp_path):
    sheet = filled(label_set, "Reviewer One", only=set(row["id"] for row in review.export_sheet(label_set)["items"][:5]))
    assert review.import_sheet(json.loads(json.dumps(sheet)), folder=tmp_path, raw=b"sheet-bytes") == 5
    stored = review.load_store(label_set, tmp_path)["items"]
    entry = next(iter(stored.values()))
    assert len(stored) == 5 and entry["reviews"][0]["reviewer"] == "Reviewer One" and entry["reviews"][0]["kind"] == "human" and entry["reviews"][0]["reviewed_on"] == "2026-12-02"
    assert entry["reviews"][0]["source_sha256"] and entry["ai_label"] in {i["ai_label"] for i in review.items(label_set)}
    report = review.summarize(label_set, tmp_path)
    assert report["human_single"] == 5 and report["human_reviewed"] == 0  # one human is not a consensus


def test_two_independent_humans_who_agree_make_an_item_human_reviewed(tmp_path):
    ids = {row["id"] for row in review.export_sheet("claims")["items"][:10]}
    review.import_sheet(filled("claims", "Reviewer One", only=ids), tmp_path)
    review.import_sheet(filled("claims", "Reviewer Two", only=ids), tmp_path)
    report = review.summarize("claims", tmp_path)
    assert report["human_reviewed"] == 10 and report["disputed"] == 0 and report["ai_agreement_with_consensus"] == 1.0
    assert report["kappa"][0]["items"] == 10


def test_the_same_person_twice_is_not_two_independent_reviewers(tmp_path):
    ids = {row["id"] for row in review.export_sheet("claims")["items"][:4]}
    review.import_sheet(filled("claims", "Reviewer One", only=ids), tmp_path)
    review.import_sheet(filled("claims", "reviewer one", only=ids), tmp_path)  # the same name in another spelling
    report = review.summarize("claims", tmp_path)
    assert report["human_reviewed"] == 0 and report["human_single"] == 4
    entry = next(iter(review.load_store("claims", tmp_path)["items"].values()))
    assert len(entry["reviews"]) == 1 and entry["reviews"][0]["history"]  # the earlier decision is kept in the history


def test_an_ai_reviewer_can_never_promote_an_item(tmp_path):
    ids = {row["id"] for row in review.export_sheet("equations")["items"][:6]}
    for name in ("Model A", "Model B", "Model C"):
        review.import_sheet(filled("equations", name, kind="ai", only=ids), tmp_path)
    report = review.summarize("equations", tmp_path)
    assert report["human_reviewed"] == 0 and report["ai_written_unreviewed"] == 64 and report["ai_reviews"] == 18
    review.import_sheet(filled("equations", "Human One", only=ids), tmp_path)
    assert review.summarize("equations", tmp_path)["human_reviewed"] == 0  # three AIs and one human are still one human


def test_disagreeing_humans_make_a_disputed_item_and_the_disagreement_is_reported(tmp_path):
    ids = {row["id"] for row in review.export_sheet("candidates")["items"][:4]}
    review.import_sheet(filled("candidates", "Reviewer One", only=ids), tmp_path)
    review.import_sheet(filled("candidates", "Reviewer Two", only=ids, decide=lambda r, t: other(r, t)), tmp_path)
    report = review.summarize("candidates", tmp_path)
    assert report["disputed"] == 4 and report["human_reviewed"] == 0 and len(report["disagreements"]) == 4
    assert set(report["disagreements"][0]["labels"]) == {"Reviewer One", "Reviewer Two"}


def test_consensus_that_differs_from_the_ai_label_is_recorded_beside_it_and_lowers_ai_agreement(tmp_path):
    ids = sorted(row["id"] for row in review.export_sheet("claims")["items"][:4])
    for name in ("Reviewer One", "Reviewer Two"):
        review.import_sheet(filled("claims", name, only=ids, decide=lambda r, t, first=ids[0]: other(r, t) if r["id"] == first else t), tmp_path)
    report = review.summarize("claims", tmp_path)
    assert report["human_reviewed"] == 4 and report["ai_agreement_with_consensus"] == 0.75
    assert review.load_store("claims", tmp_path)["items"][ids[0]]["ai_label"] == next(i["ai_label"] for i in review.items("claims") if i["id"] == ids[0])  # the AI label is never overwritten


def test_cohen_kappa_matches_known_values():
    assert review.cohen_kappa(["a", "a", "b", "b"], ["a", "a", "b", "b"]) == 1.0
    assert review.cohen_kappa(["a", "a", "b", "b"], ["a", "b", "a", "b"]) == 0.0
    assert review.cohen_kappa(["y"] * 20 + ["n"] * 5 + ["y"] * 10 + ["n"] * 15, ["y"] * 20 + ["y"] * 5 + ["n"] * 10 + ["n"] * 15) == 0.4  # the textbook 2x2 example (kappa 0.40)
    assert review.cohen_kappa([], []) is None and review.cohen_kappa(["a", "a"], ["a", "a"]) is None  # undefined, not 1


def test_kappa_is_reported_per_reviewer_pair(tmp_path):
    ids = sorted(row["id"] for row in review.export_sheet("equations")["items"][:8])
    flip = set(ids[:2])
    review.import_sheet(filled("equations", "Reviewer One", only=ids), tmp_path)
    review.import_sheet(filled("equations", "Reviewer Two", only=ids, decide=lambda r, t: other(r, t) if r["id"] in flip else t), tmp_path)
    pair = review.summarize("equations", tmp_path)["kappa"][0]
    assert pair["items"] == 8 and pair["kappa"] is not None and pair["kappa"] < 1.0


@pytest.mark.parametrize("change,message", [({"format": "nope"}, "not a review sheet"), ({"label_set": "bogus"}, "unknown label set"), ({"reviewer": {"name": "", "kind": "human"}}, "no reviewer"),
                                             ({"reviewer": {"name": "X", "kind": "robot"}}, "kind"), ({"reviewed_on": "yesterday"}, "not a date")])
def test_a_bad_sheet_is_refused_and_nothing_is_recorded(tmp_path, change, message):
    sheet = {**filled("claims", "Reviewer One", only={"claim-1s"}), **change}
    with pytest.raises(review.ReviewError, match=message):
        review.import_sheet(sheet, tmp_path)
    assert not [p for p in tmp_path.glob("*.json") if p.name != review.KEYS]  # the test harness issued the synthetic reviewer's key; no review store was written


def test_an_unknown_item_or_an_answer_outside_the_choices_is_refused(tmp_path):
    sheet = filled("claims", "Reviewer One", only={"claim-1s"})
    sheet["items"][0]["decision"] = "maybe"
    with pytest.raises(review.ReviewError, match="not one of"):
        review.import_sheet(sheet, tmp_path)
    sheet = filled("claims", "Reviewer One", only={"claim-1s"})
    sheet["items"].append({"id": "claim-404", "decision": "supported"})
    with pytest.raises(review.ReviewError, match="unknown item"):
        review.import_sheet(sheet, tmp_path)


def test_the_cli_exports_imports_and_reports_for_every_label_set(tmp_path):
    def cli(*args):
        return subprocess.run([sys.executable, "-m", "backend.prereqai_eval", *args], cwd=ROOT, capture_output=True, text=True, timeout=120)

    for label_set in SETS:
        out = tmp_path / f"{label_set}.json"
        assert cli("--review-export", label_set, "--review-out", str(out)).returncode == 0
        assert json.loads(out.read_text())["label_set"] == label_set
    status = cli("--review-status")
    assert status.returncode == 0 and "human-validated labels: 0 of 1099" in status.stdout and "no person has reviewed any of them yet" in status.stdout
    assert cli("--review-export", "bogus").returncode == 2
    assert cli("--review-status", "claims", "--json").returncode == 0


def test_the_repository_holds_no_review_yet_so_the_human_validated_count_is_zero():
    assert not (review.REVIEWS).exists() or not list(review.REVIEWS.glob("*.json")), "real reviews are committed with their provenance; none exist yet"
    assert all(report["human_reviewed"] == 0 for report in review.summary_all().values())


def test_the_gate_reports_human_validated_and_provisional_counts_separately():
    from backend.prereqai_eval import gate

    lines = review.render(review.summary_all())
    assert lines[-1].startswith("human-validated labels: 0 of 1099; the other 1099 are provisional")
    import inspect

    assert "review.summary_all()" in inspect.getsource(gate.run_gate) and "review.render" in inspect.getsource(gate.render_gate)
