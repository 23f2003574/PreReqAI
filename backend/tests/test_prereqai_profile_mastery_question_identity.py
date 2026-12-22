"""The mastery a profile reports is estimated with each question's own id, so the rules that depend on the question (its difficulty, how many answers a guesser chooses among, repeats) hold there as they do everywhere else."""
from datetime import datetime, timedelta, timezone

import pytest

from backend import learner_profile, mastery_model, spaced_review
from backend.tutor.quiz_session import ASKABLE

pytestmark = pytest.mark.prereqai

NOW = datetime(2026, 12, 22, 10, tzinfo=timezone.utc)
EASY = {c: [i for i, q in enumerate(items, 1) if q["difficulty"] == "Easy"] for c, items in ASKABLE.items() if not c.startswith("Math: ")}
EASY = {c: numbers for c, numbers in EASY.items() if len(numbers) >= 2}


def history(concept, identifiers, days=(6, 4, 2), correct=True):
    quiz = {}
    for day in days:
        for identifier in identifiers:
            quiz[identifier] = spaced_review.update(quiz.get(identifier), concept, "knew" if correct else "missed", NOW - timedelta(days=day), {"correct": correct, "confidence": "medium", "seconds": 20})
    return quiz


def status(quiz):
    return learner_profile.mastery(quiz, NOW)[0]


def test_easy_answers_alone_never_make_any_concept_mastered():
    assert len(EASY) >= 40
    rated = [c for c, numbers in EASY.items() if status(history(c, [f"{c}:{n}" for n in numbers]))["status"] == "mastered"]
    assert rated == []


def test_the_reason_names_the_missing_harder_answer():
    assert "Easy question" in status(history("Softmax", ["Softmax:1", "Softmax:3"]))["mastery_reason"]


def test_mixed_difficulty_over_several_days_is_mastered_and_offered():
    quiz = history("Softmax", ["Softmax:1", "Softmax:2", "Softmax:3"])
    assert status(quiz)["status"] == "mastered" and "Softmax" in learner_profile.mastered(quiz, NOW)
    assert learner_profile.mastered(history("Softmax", ["Softmax:1", "Softmax:3"]), NOW) == {}  # what is not mastered is not suggested as known


def test_one_question_repeated_is_not_mastery():
    assert status(history("Softmax", ["Softmax:2"], days=(9, 7, 5, 3, 2, 1)))["status"] != "mastered"


def test_true_or_false_answers_count_as_a_choice_of_two():
    identifiers = ["claim~p-abcdef1234:1", "claim~p-abcdef1234:2"]
    quiz = history("Transformer", identifiers, days=(4, 3, 2, 1))
    answers = [((True, "medium", i), NOW - timedelta(days=d)) for d in (4, 3, 2, 1) for i in identifiers]
    direct = mastery_model.estimate([a for a, _ in answers], [t for _, t in answers])
    row = status(quiz)
    assert not direct["mastered"] and row["status"] != "mastered"


@pytest.mark.parametrize("identifiers", [["Softmax:1", "Softmax:3"], ["Softmax:1", "Softmax:2", "Softmax:3"], ["Softmax:2"]])
def test_profile_and_trajectory_give_the_same_verdict(identifiers):
    quiz = history("Softmax", identifiers)
    last = learner_profile.mastery_trajectory(quiz)[0]["points"][-1]
    row = status(quiz)
    assert last["mastered"] == (row["status"] in ("mastered", "needs_refresh"))


def test_easy_only_answers_have_no_refresh_forecast():
    assert learner_profile.refresh_forecast(history("Softmax", ["Softmax:1", "Softmax:3"]), NOW, 365) == []
