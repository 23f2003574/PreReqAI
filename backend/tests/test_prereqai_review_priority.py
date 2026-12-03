"""Review priority: where one more human label would matter most. A prioritisation of reviewers' time, not validation and not a correctness score."""
import json
import random
import subprocess
import sys

import pytest

from backend.prereqai_eval import review

pytestmark = pytest.mark.prereqai


def _synthetic(monkeypatch, sizes):
    """A label set of papers with the given numbers of items; every AI label is 'yes'."""
    rows = [{"id": f"{paper}:{n}", "context": {"paper": paper}, "choices": ["yes", "no"], "ai_label": "yes"} for paper, size in sizes.items() for n in range(size)]
    monkeypatch.setitem(review.LABEL_SETS, "synthetic", lambda: iter(rows))
    return rows


def _metric(rows, flipped):
    """The oracle: the mean over papers of the share of 'yes' labels, after the people's labels flip the given items."""
    per = {}
    for row in rows:
        per.setdefault(row["context"]["paper"], []).append(0 if row["id"] in flipped else 1)
    return sum(sum(v) / len(v) for v in per.values()) / len(per)


def test_the_top_items_move_the_score_more_than_a_random_selection(monkeypatch, tmp_path):
    rows = _synthetic(monkeypatch, {"tiny": 3, "small": 6, "medium": 20, "large": 60, "huge": 120})
    top = {r["id"] for r in review.priority_order("synthetic", tmp_path)[:20]}
    base = _metric(rows, set())
    moved_top = abs(_metric(rows, top) - base)
    rng = random.Random(1)
    randoms = [abs(_metric(rows, {r["id"] for r in rng.sample(rows, 20)}) - base) for _ in range(200)]
    assert moved_top > max(randoms) and moved_top > 2 * sum(randoms) / len(randoms)


def test_the_ranking_is_deterministic_and_every_item_has_a_reason(monkeypatch, tmp_path):
    _synthetic(monkeypatch, {"a": 4, "b": 9})
    first, second = review.priority_order("synthetic", tmp_path), review.priority_order("synthetic", tmp_path)
    assert first == second and all(r["reasons"] and 0 <= r["score"] <= 1 for r in first)
    assert [r["score"] for r in first] == sorted((r["score"] for r in first), reverse=True)


def test_the_blind_priority_sheet_does_not_reveal_the_ai_label_or_its_direction(monkeypatch, tmp_path):
    _synthetic(monkeypatch, {"a": 4, "b": 9})
    sheet = review.export_sheet("synthetic", priority=5, folder=tmp_path)
    text = json.dumps(sheet)
    assert sheet["blind"] and sheet["prioritised"] == 5 and len(sheet["items"]) == 5 and "ai_label" not in text
    assert all(row["priority"]["note"] == "review priority, not a correctness score" and row["priority"]["rank"] == i for i, row in enumerate(sheet["items"], 1))
    assert not any(label in " ".join(r for row in sheet["items"] for r in row["priority"]["reasons"]) for label in (" yes", " no"))


def test_people_reaching_consensus_remove_an_item_and_a_single_review_or_dispute_raises_it(monkeypatch, tmp_path):
    rows = _synthetic(monkeypatch, {"a": 5})

    def sheet(name, decisions):
        s = review.export_sheet("synthetic", folder=tmp_path)
        s["reviewer"], s["reviewed_on"] = {"name": name, "kind": "human"}, "2026-12-03"
        for row in s["items"]:
            row["decision"] = decisions.get(row["id"])
        return s

    review.import_sheet(sheet("One", {"a:0": "yes", "a:1": "yes", "a:2": "no"}), tmp_path)
    review.import_sheet(sheet("Two", {"a:0": "yes", "a:2": "yes"}), tmp_path)
    order = [r["id"] for r in review.priority_order("synthetic", tmp_path)]
    assert "a:0" not in order  # two people agree
    assert order[0] == "a:2" and order.index("a:1") < order.index("a:3")  # the dispute first, then the item one person has seen, then the untouched
    assert len(rows) == 5
    sheet_out = review.export_sheet("synthetic", priority=3, folder=tmp_path)
    assert review.import_sheet({**sheet_out, "reviewer": {"name": "Three", "kind": "human"}, "reviewed_on": "2026-12-03", "items": [{**r, "decision": "yes"} for r in sheet_out["items"]]}, tmp_path) == 3


def test_reported_quiz_questions_rise_and_the_reason_says_so(tmp_path):
    base = review.priority_order("quiz", tmp_path)
    flagged = review.priority_order("quiz", tmp_path, flags={"Softmax:2": 3})
    rank = {r["id"]: i for i, r in enumerate(flagged)}
    assert rank["Softmax:2"] < {r["id"]: i for i, r in enumerate(base)}["Softmax:2"] and rank["Softmax:2"] < 20
    assert any("reported 3 time(s)" in reason for reason in flagged[rank["Softmax:2"]]["reasons"])


def test_a_bad_priority_is_refused(monkeypatch, tmp_path):
    _synthetic(monkeypatch, {"a": 2})
    for bad in (0, -1, True, 2.5):
        with pytest.raises(review.ReviewError):
            review.export_sheet("synthetic", priority=bad, folder=tmp_path)


def test_the_command_exports_the_top_items_with_the_learner_reports_applied(tmp_path):
    flags = tmp_path / "question_flags.json"
    flags.write_text(json.dumps({"format": "prereqai-question-flags", "flags": [{"question_id": "Dropout:1"}]}))
    out = subprocess.run([sys.executable, "-m", "backend.prereqai_eval", "--review-export", "quiz", "--priority", "5", "--flags", str(flags)], capture_output=True, text=True, timeout=120)
    sheet = json.loads(out.stdout)
    assert out.returncode == 0 and len(sheet["items"]) == 5 and "ai_label" not in out.stdout and sheet["items"][0]["priority"]["rank"] == 1
