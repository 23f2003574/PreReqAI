"""Reviewer keys: a human review counts only with a key the application issued, and one key is one reviewer."""
import json

import pytest

from backend.prereqai_eval import review, reviewed_eval

pytestmark = pytest.mark.prereqai
SET = "claims"


def _sheet(name, key, ids, kind="human"):
    sheet = review.export_sheet(SET)
    sheet["reviewer"], sheet["reviewed_on"] = {"name": name, "kind": kind, **({"key": key} if key else {})}, "2026-12-04"
    truth = {i["id"]: i["ai_label"] for i in review.items(SET)}
    for row in sheet["items"]:
        row["decision"] = truth[row["id"]] if row["id"] in ids else None
    return sheet


def _ids(n=3):
    return [i["id"] for i in review.items(SET)][:n]


def test_a_human_sheet_without_a_valid_key_is_refused_and_records_nothing(tmp_path):
    for key in (None, "prk-forged"):
        with pytest.raises(review.ReviewError, match="reviewer key"):
            review.import_sheet(_sheet("Ada", key, _ids()), tmp_path)
    assert not (tmp_path / f"{SET}.json").exists()


def test_a_key_works_only_for_the_name_it_was_issued_to(tmp_path):
    key = review.issue_key("Ada", tmp_path)
    with pytest.raises(review.ReviewError, match="different reviewer name"):
        review.import_sheet(_sheet("Grace", key, _ids()), tmp_path)
    assert review.import_sheet(_sheet("ada", key, _ids()), tmp_path) == 3


def test_only_a_hash_of_the_key_is_stored_and_a_name_gets_one_key(tmp_path):
    key = review.issue_key("Ada", tmp_path)
    assert key not in (tmp_path / review.KEYS).read_text()
    with pytest.raises(review.ReviewError, match="already issued"):
        review.issue_key("ADA", tmp_path)


def test_one_key_cannot_satisfy_a_two_reviewer_requirement_but_two_keys_can(tmp_path):
    ids = _ids()
    first = review.issue_key("Ada", tmp_path)
    review.import_sheet(_sheet("Ada", first, ids), tmp_path)
    review.import_sheet(_sheet("Ada", first, ids), tmp_path)  # the same key again, however often
    assert review.summarize(SET, tmp_path)["human_reviewed"] == 0 and review.consensus(SET, tmp_path) == {}
    second = review.issue_key("Grace", tmp_path)
    review.import_sheet(_sheet("Grace", second, ids), tmp_path)
    assert review.summarize(SET, tmp_path)["human_reviewed"] == 3 and set(review.consensus(SET, tmp_path)) == set(ids)


def test_ai_and_synthetic_reviewers_need_no_key_and_never_count(tmp_path):
    ids = _ids()
    review.import_sheet(_sheet("model-a", None, ids, "ai"), tmp_path)
    review.import_sheet(_sheet("fixture-b", None, ids, "synthetic"), tmp_path)
    store = review.load_store(SET, tmp_path)["items"][ids[0]]["reviews"]
    assert {r["kind"] for r in store} == {"ai", "synthetic"} and review.summarize(SET, tmp_path)["human_reviewed"] == 0


def test_a_human_entry_with_no_key_in_a_store_never_counts_as_a_reviewer(tmp_path):
    ids = _ids(1)
    review.import_sheet(_sheet("model-a", None, ids, "ai"), tmp_path)
    path = tmp_path / f"{SET}.json"
    store = json.loads(path.read_text())
    for label in ("A", "B"):  # hand-edited entries claiming two humans
        store["items"][ids[0]]["reviews"].append({"reviewer": label, "kind": "human", "reviewed_on": "2026-12-04", "label": "supported", "source_sha256": "", "blind": True, "history": []})
    path.write_text(json.dumps(store))
    assert review.summarize(SET, tmp_path)["human_reviewed"] == 0 and review.consensus(SET, tmp_path) == {}


def test_the_repository_still_has_no_human_review_and_the_evaluation_says_so():
    assert reviewed_eval.report()["reviewed_total"] == 0
    assert all(r["human_reviewed"] == 0 for r in review.summary_all().values())
