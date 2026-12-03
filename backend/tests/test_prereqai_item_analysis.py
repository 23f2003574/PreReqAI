"""Answer choices persist in the learner profile (bounded, backward compatible) and the item analysis finds a planted miskeyed question without claiming anything about real learners from too little data."""
import json
import random
from datetime import datetime, timedelta, timezone

import pytest

from backend import learner_profile, spaced_review
from backend.prereqai_eval import item_analysis
from backend.tutor import diagnostic
from backend.tutor.quiz_session import question_id

pytestmark = pytest.mark.prereqai
START = datetime(2026, 12, 1, 9, tzinfo=timezone.utc)
QUESTIONS = [question_id(c, n) for c in ("Softmax", "Dropout", "Gradient Descent", "Overfitting") for n in (1, 2, 3)]
MISKEYED = QUESTIONS[4]


def _distractor(identifier):
    options, keyed = diagnostic.options_for(identifier), diagnostic.distractor_pool(identifier)[2]
    return next(t for t in options if t != keyed)


def _answer(entry, identifier, correct, text, seconds, moment):
    concept = identifier.rpartition(":")[0]
    graded = {"correct": correct, "confidence": "medium", "choice_code": diagnostic.choice_code(text, correct), "seconds": seconds}
    return spaced_review.update(entry, concept, "knew" if correct else "missed", moment, graded)


def _corpus(tmp_path, learners=40, seed=7):
    rng, paths = random.Random(seed), []
    for number in range(learners):
        ability = number / (learners - 1)  # 0 (weakest) .. 1 (strongest)
        quiz = {}
        for index, identifier in enumerate(QUESTIONS):
            moment = START + timedelta(hours=index)
            if identifier == MISKEYED:  # strong learners reject the key and agree on one wrong option; weak ones guess
                strong = ability > 0.5 and rng.random() < 0.85
                text = _distractor(identifier) if strong else None
                correct = (not strong) and rng.random() < 0.5
                text = text or (_keyed(identifier) if correct else _distractor(identifier))
            else:
                correct = rng.random() < 0.15 + 0.8 * ability
                text = _keyed(identifier) if correct else _distractor(identifier)
            quiz[identifier] = _answer(None, identifier, correct, text, rng.uniform(5, 40), moment)
        path = tmp_path / f"p{number}.json"
        path.write_text(json.dumps({"quiz": quiz}))
        paths.append(path)
    return paths


def _keyed(identifier):
    return diagnostic.distractor_pool(identifier)[2]


def test_choices_and_times_are_stored_in_the_profile_entry_and_validated(tmp_path):
    entry = _answer(None, "Softmax:1", False, _distractor("Softmax:1"), 12.4, START)
    assert list(entry["choices"]) == [diagnostic.choice_code(_distractor("Softmax:1"), False)] and entry["timed_answers"] == 1 and entry["timed_seconds"] == 12
    again = _answer(entry, "Softmax:1", True, _keyed("Softmax:1"), 3, START + timedelta(days=1))
    assert again["choices"]["k"] == 1 and again["timed_answers"] == 2 and again["timed_seconds"] == 15
    assert learner_profile._quiz_entries({"Softmax:1": again})["Softmax:1"]["choices"] == again["choices"]


def test_an_entry_saved_before_choices_existed_still_loads_and_gains_them():
    old = {"concept": "Softmax", "attempts": 1, "knew": 1, "missed": 0, "streak": 1, "last_outcome": "knew", "first_seen": "2026-11-01T09:00:00Z", "last_seen": "2026-11-01T09:00:00Z", "interval_hours": 24, "due": "2026-11-02T09:00:00Z"}
    loaded = learner_profile._quiz_entries({"Softmax:1": old})["Softmax:1"]
    assert "choices" not in loaded
    updated = _answer(loaded, "Softmax:1", True, _keyed("Softmax:1"), 5, START)
    assert updated["choices"] == {"k": 1}


def test_the_stored_choices_are_bounded_whatever_is_answered():
    entry = None
    for number in range(30):
        entry = spaced_review.update(entry, "Softmax", "missed", START + timedelta(minutes=number), {"correct": False, "confidence": "low", "choice_code": f"{number:08x}", "seconds": 99999})
    assert len(entry["choices"]) <= spaced_review.MAX_CHOICES + 1 and entry["choices"]["other"] == 22
    assert entry["timed_seconds"] == 30 * spaced_review.MAX_SECONDS
    learner_profile._quiz_entries({"Softmax:1": entry})


@pytest.mark.parametrize("bad", [{"choices": {"zz": 1}}, {"choices": {"k": 0}}, {"timed_answers": 1, "timed_seconds": 10**9}])
def test_invalid_choice_or_time_fields_are_rejected(bad):
    entry = _answer(None, "Softmax:1", True, _keyed("Softmax:1"), 5, START)
    with pytest.raises(learner_profile.ProfileError):
        learner_profile._quiz_entries({"Softmax:1": {**entry, **bad}})


def test_the_diagnostic_records_the_choice_code_and_response_time():
    from types import SimpleNamespace

    session = SimpleNamespace(quiz_attempts=[], quiz_pending={}, paper=SimpleNamespace(concepts=[SimpleNamespace(name="Softmax")]))
    question = diagnostic.serve(session, "Softmax")
    wrong = next(i for i, t in enumerate(question["options"]) if t != _keyed(question["question_id"]))
    diagnostic.grade(session, question["question_id"], wrong, "low")
    attempt = session.quiz_attempts[-1]
    assert len(attempt["choice_code"]) == 8 and attempt["seconds"] >= 0


def test_the_planted_miskey_is_the_only_question_flagged_for_review(tmp_path):
    report = item_analysis.analyse(item_analysis.load(_corpus(tmp_path)))
    assert report["learners"] == 40 and report["review_candidates"] == [MISKEYED]
    row = next(q for q in report["questions"] if q["question_id"] == MISKEYED)
    assert row["possible_miskey"]["picked_by_top_third"] > row["possible_miskey"]["keyed_picked_by_top_third"]
    healthy = next(q for q in report["questions"] if q["question_id"] == QUESTIONS[0])
    assert healthy["discrimination"] > 0.1 and "possible_miskey" not in healthy
    assert row["discrimination"] is None or row["discrimination"] < healthy["discrimination"]


def test_unchosen_options_are_reported_per_question(tmp_path):
    report = item_analysis.analyse(item_analysis.load(_corpus(tmp_path)))
    assert all(isinstance(q.get("unchosen_options", []), list) for q in report["questions"]) and "unchosen_options" in report["flags"]


def test_too_few_learners_give_a_descriptive_only_report_that_judges_no_question(tmp_path):
    report = item_analysis.analyse(item_analysis.load(_corpus(tmp_path, learners=6)))
    assert report["validity"]["descriptive_only"] and "needed to say anything about real learners" in report["validity"]["refused_because"][0]
    assert not any(q["judged"] for q in report["questions"]) and report["review_candidates"] == []


def test_the_report_reads_only_the_profiles_it_is_given_and_ignores_damaged_ones(tmp_path):
    paths = _corpus(tmp_path / "a" if (tmp_path / "a").mkdir() is None else tmp_path, learners=10)
    (tmp_path / "bad.json").write_text("{not json")
    other = tmp_path / "other"
    other.mkdir()
    (other / "x.json").write_text(json.dumps({"quiz": {"Softmax:1": {"graded_attempts": 99, "graded_correct": 0}}}))
    report = item_analysis.analyse(item_analysis.load([*paths, tmp_path / "bad.json", tmp_path / "missing.json"]))
    assert report["learners"] == 10 and report["answers"] == 10 * len(QUESTIONS)


def test_the_command_prints_the_report_and_says_it_is_descriptive(tmp_path):
    import subprocess
    import sys

    paths = _corpus(tmp_path, learners=6)
    out = subprocess.run([sys.executable, "-m", "backend.prereqai_eval", "--item-analysis", *[a for p in paths for a in ("--profile", str(p))]], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0 and "ITEM ANALYSIS: 6 learners" in out.stdout and "DESCRIPTIVE ONLY" in out.stdout and "never proof" in out.stdout
