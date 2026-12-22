"""Every askable concept has a question above Easy, so its mastery can be shown under the rule that Easy answers alone never establish it (23 Dec 2026: ten concepts had only Easy
questions and stayed "progressing" after any number of correct answers). The rule itself is unchanged."""
import tempfile
from datetime import timedelta
from pathlib import Path

import pytest

from backend import learner_profile, spaced_review
from backend.tutor.quiz_bank import QUIZ_EXPLANATIONS
from backend.tutor.quiz_bank_depth import MEDIUM_ROWS
from backend.tutor.quiz_session import ASKABLE

pytestmark = pytest.mark.prereqai
NOW = spaced_review.now()
FORMERLY_EASY_ONLY = ["Positional Encoding", "Vision Transformer", "Convolutional Neural Network", "Embedding", "Parameter-Efficient Fine-Tuning", "Principal Component Analysis",
                      "K-Means Clustering", "Retrieval-Augmented Generation", "Self-Supervised Learning", "Graphs"]


def test_every_askable_concept_has_a_question_above_easy():
    assert [c for c, items in ASKABLE.items() if items and all(q["difficulty"] == "Easy" for q in items)] == []


def test_the_new_questions_are_medium_with_an_answer_and_an_explanation():
    assert sorted(row[0] for row in MEDIUM_ROWS) == sorted(FORMERLY_EASY_ONLY)
    for concept, question, answer, explanation, difficulty in MEDIUM_ROWS:
        assert difficulty == "Medium" and question.endswith("?") and len(answer) > 40 and explanation
        assert sum(q["question"] == question for q in ASKABLE[concept]) == 1 and QUIZ_EXPLANATIONS[(concept, question)] == explanation


def test_existing_question_identifiers_are_unchanged():
    for concept, question, *_ in MEDIUM_ROWS:
        assert ASKABLE[concept][-1]["question"] == question and ASKABLE[concept][0]["difficulty"] == "Easy"


def test_no_new_answer_is_also_another_questions_answer():
    answers = [q["answer"] for items in ASKABLE.values() for q in items]
    assert all(answers.count(row[2]) == 1 for row in MEDIUM_ROWS)


@pytest.mark.parametrize("concept", FORMERLY_EASY_ONLY)
def test_correct_answers_on_every_question_over_several_days_reach_mastery(concept):
    path = Path(tempfile.mkdtemp()) / "x.json"
    for days in (20, 12, 6, 3, 1):
        for number in range(1, len(ASKABLE[concept]) + 1):
            learner_profile.record_quiz(path, f"{concept}:{number}", concept, "knew", NOW - timedelta(days=days), {"correct": True, "confidence": "high", "seconds": 25})
    row = next(m for m in learner_profile.mastery(learner_profile.load_full(path)[0]["quiz"], NOW) if m["concept"] == concept)
    assert row["status"] == "mastered"


@pytest.mark.parametrize("concept", FORMERLY_EASY_ONLY)
def test_easy_answers_alone_still_do_not_establish_mastery(tmp_path, concept):
    path = tmp_path / "x.json"
    for days in (20, 12, 6, 3, 1):
        for number, question in enumerate(ASKABLE[concept], 1):
            if question["difficulty"] == "Easy":
                learner_profile.record_quiz(path, f"{concept}:{number}", concept, "knew", NOW - timedelta(days=days), {"correct": True, "confidence": "high", "seconds": 25})
    row = next(m for m in learner_profile.mastery(learner_profile.load_full(path)[0]["quiz"], NOW) if m["concept"] == concept)
    assert row["status"] != "mastered"
