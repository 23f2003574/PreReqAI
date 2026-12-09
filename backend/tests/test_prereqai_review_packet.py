"""Blinded stratified review packets: stratification, blindness, reviewer separation, import validation, agreement and the zero-review state."""
import copy
import json

import pytest

from backend.prereqai_eval import review, review_packet as rp

pytestmark = pytest.mark.prereqai


@pytest.fixture
def folder(tmp_path):
    return tmp_path


def packet(folder, size=12, seed="s1", sets=("prerequisites", "claims")):
    return rp.build(size, seed, label_sets=sets, folder=folder)


def test_the_sample_is_deterministic_stratified_and_never_larger_than_asked(folder):
    first, second = packet(folder), packet(folder)
    assert first == second and packet(folder, seed="other") != first
    for name, found in first["sets"].items():
        assert len(found["ids"]) == len(set(found["ids"])) <= 12
        assert sum(s["sample"] for s in found["strata"].values()) == len(found["ids"])
        assert all(s["sample"] <= s["population"] for s in found["strata"].values())
        covered = sum(1 for s in found["strata"].values() if s["sample"])
        assert covered == min(len(found["strata"]), len(found["ids"]))  # every stratum is represented while the size allows


def test_a_large_sample_covers_every_stratum_and_a_tiny_one_is_capped(folder):
    wide = rp.build(10, "x", label_sets=("quiz",), folder=folder)["sets"]["quiz"]
    assert len(wide["strata"]) > 10 and len(wide["ids"]) == 10  # fewer places than strata: some strata are left out, and the report says so
    row = rp.report(rp.build(10, "x", label_sets=("quiz",), folder=folder))[0]
    assert row["strata_covered"] < row["strata"] and 0 < row["margin_of_error_95"] < 0.35
    with pytest.raises(review.ReviewError):
        rp.sample("claims", 0, "x", folder)


def test_sheets_are_blind_identical_for_both_reviewers_and_restricted_to_the_sample(folder):
    pk = packet(folder)
    made = rp.sheets(pk, folder)
    for name, sheet in made.items():
        assert sheet["blind"] is True and {r["id"] for r in sheet["items"]} == set(pk["sets"][name]["ids"])
        assert not any("ai_label" in row for row in sheet["items"]) and all(row["decision"] is None for row in sheet["items"])
    assert json.dumps(made) == json.dumps(rp.sheets(pk, folder))  # reviewer A and B receive the same items


def test_zero_reviews_before_anyone_reviews_and_building_a_packet_creates_none(folder):
    pk = packet(folder)
    assert all(p["no_human"] == p["sample"] and p["human_reviewed"] == 0 and p["kappa"] == [] for p in rp.progress(pk, folder).values())
    assert all(s["human_reviewed"] == 0 for s in review.summary_all(folder).values())




def test_two_independent_reviewers_produce_consensus_agreement_and_progress(folder):
    pk = packet(folder, sets=("claims",))
    keys = {}
    sheets_ = []
    for who in ("ana", "ben"):
        keys[who] = review.issue_key(who, folder)
        sheet = copy.deepcopy(rp.sheets(pk, folder)["claims"])
        sheet["reviewer"] = {"name": who, "kind": "human", "key": keys[who]}
        for row in sheet["items"]:
            row["decision"] = row["choices"][0]
        sheets_.append(sheet)
    sheets_[1]["items"][0]["decision"] = sheets_[1]["items"][0]["choices"][-1]  # one disagreement
    for sheet in sheets_:
        assert rp.import_sheet(sheet, pk, folder) == len(sheet["items"])
    done = rp.progress(pk, folder)["claims"]
    assert done["two_or_more"] == done["sample"] and done["disputed"] == 1 and done["human_reviewed"] == done["sample"] - 1
    assert done["kappa"][0]["items"] == done["sample"] and done["kappa"][0]["kappa"] is not None


def test_import_refuses_non_blind_foreign_unkeyed_and_out_of_sample_sheets(folder):
    pk = packet(folder, sets=("claims",))
    key = review.issue_key("cy", folder)
    base = copy.deepcopy(rp.sheets(pk, folder)["claims"])
    base["reviewer"] = {"name": "cy", "kind": "human", "key": key}
    base["items"][0]["decision"] = base["items"][0]["choices"][0]
    revealed = copy.deepcopy(base)
    revealed["items"][0]["ai_label"] = "x"
    foreign = copy.deepcopy(base)
    foreign["label_set"] = "equations"
    outside = copy.deepcopy(base)
    outside["items"].append({"id": "not-in-the-sample", "decision": "yes", "choices": ["yes"]})
    unblind = copy.deepcopy(base)
    unblind["blind"] = False
    wrong_key = copy.deepcopy(base)
    wrong_key["reviewer"]["key"] = "not-a-key"
    for bad in (revealed, foreign, outside, unblind, wrong_key):
        with pytest.raises(review.ReviewError):
            rp.import_sheet(bad, pk, folder)
    assert rp.progress(pk, folder)["claims"]["no_human"] == len(pk["sets"]["claims"]["ids"])  # nothing was recorded
    with pytest.raises(review.ReviewError):
        rp.import_sheet(base, {"format": "x"}, folder)


def test_an_ai_or_synthetic_reviewer_never_counts_towards_human_review(folder):
    pk = packet(folder, sets=("claims",))
    sheet = copy.deepcopy(rp.sheets(pk, folder)["claims"])
    sheet["reviewer"] = {"name": "bot", "kind": "ai"}
    for row in sheet["items"]:
        row["decision"] = row["choices"][0]
    rp.import_sheet(sheet, pk, folder)
    done = rp.progress(pk, folder)["claims"]
    assert done["no_human"] == done["sample"] and done["human_reviewed"] == 0


def test_the_command_line_writes_a_packet_and_progress_is_zero(tmp_path, monkeypatch, capsys):
    from backend.prereqai_eval import __main__ as cli

    monkeypatch.setattr(review, "REVIEWS", tmp_path / "reviews")
    out = tmp_path / "pk"
    assert cli.main(["--review-packet", "5", "--review-out", str(out)]) == 0
    assert (out / "packet.json").is_file() and len(list(out.glob("sheet-*.json"))) == len(review.LABEL_SETS)
    capsys.readouterr()
    assert cli.main(["--packet-progress", str(out / "packet.json")]) == 0
    progress = json.loads(capsys.readouterr().out)
    assert all(p["human_reviewed"] == 0 and p["no_human"] == p["sample"] for p in progress.values())
