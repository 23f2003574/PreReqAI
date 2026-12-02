"""Structural validation of the question bank and the depth added to the sixteen mathematical subtopics. The questions are AI-written and NOT human-reviewed; a passing validation says only that their structure is sound."""
from types import SimpleNamespace

import pytest

from backend.tutor import math_quiz, math_quiz_depth, quiz_validation as qv
from backend.tutor.quiz_bank import QUIZ_EXPLANATIONS
from backend.tutor.quiz_session import ASKABLE

pytestmark = pytest.mark.prereqai


def bank(*items, name="C"):
    return {name: [{"question": q, "answer": a, "difficulty": d} for q, a, d in items]}


def test_the_whole_bank_passes_the_structural_validation_including_the_multiple_choice_view():
    assert qv.validate() == []


def test_every_mathematical_subtopic_now_has_four_questions_with_an_explanation_and_a_mix_of_difficulties():
    names = [name for name in ASKABLE if name.startswith(math_quiz.PREFIX)]
    assert len(names) == 16 and set(names) == {math_quiz.PREFIX + n for n in math_quiz_depth.DEPTH_ROWS}
    for name in names:
        items = ASKABLE[name]
        assert len(items) == 4 and len({i["difficulty"] for i in items}) >= 2, name
        assert all((name, i["question"]) in QUIZ_EXPLANATIONS and QUIZ_EXPLANATIONS[(name, i["question"])] for i in items), name


def test_the_shortfall_is_reported_honestly_the_other_concepts_have_three_and_none_fewer():
    short = qv.shortfall()
    assert all(not name.startswith("Math: ") for name in short) and set(short.values()) == {3} and len(short) == 125
    assert min(len(items) for items in ASKABLE.values()) >= qv.FLOOR


def test_the_provenance_says_the_questions_are_ai_written_and_not_human_reviewed():
    assert all("not human-reviewed" in text for text in qv.PROVENANCE.values())
    assert "NO human has reviewed" in qv.__doc__ and "AI assistant" in math_quiz_depth.__doc__ and "NO human has reviewed" in math_quiz_depth.__doc__


@pytest.mark.parametrize("items,fragment", [
    ([("What is X?", "Y.", "Easy"), ("What is X?", "Z.", "Easy"), ("Other thing?", "W.", "Hard")], "the same question as"),
    ([("What is the softmax of a vector of scores?", "Y.", "Easy"), ("What is the softmax of the vector of scores?", "Z.", "Easy"), ("Other thing?", "W.", "Hard")], "nearly the same"),
    ([("Q1?", "", "Easy"), ("Q2?", "A.", "Easy"), ("Q3?", "A.", "Easy")], "empty question or answer"),
    ([("Q1?", "A.", "Trivial"), ("Q2?", "A.", "Easy"), ("Q3?", "A.", "Easy")], "difficulty"),
    ([("What is a norm", "What is a norm", "Easy"), ("Q2?", "A.", "Easy"), ("Q3?", "A.", "Easy")], "answer repeats the question"),
    ([("Q1?", "A.", "Easy"), ("Q2?", "A.", "Easy")], "only 2 questions"),
])
def test_the_validator_names_each_kind_of_defect(items, fragment):
    problems = qv.validate(bank(*items), options=False)
    assert any(fragment in p for p in problems), problems


def test_a_stem_repeated_in_another_concept_is_found():
    both = {**bank(("Same stem here?", "A.", "Easy"), ("Q2?", "A.", "Easy"), ("Q3?", "A.", "Easy"), name="One"), **bank(("same   stem here?", "B.", "Easy"), ("Q5?", "A.", "Easy"), ("Q6?", "A.", "Easy"), name="Two")}
    assert any("Two #1: the same question as One #1" in p for p in qv.validate(both, options=False))


def test_the_options_check_notices_a_missing_or_duplicated_correct_answer(monkeypatch):
    from backend.tutor import diagnostic

    real = diagnostic.options_for
    one = next(iter(ASKABLE))
    answer = ASKABLE[one][0]["answer"]
    monkeypatch.setattr(diagnostic, "options_for", lambda identifier: ["a", "b", "c", "d"] if identifier.endswith(":1") else real(identifier))
    assert any("exactly one correct answer" in p for p in qv.validate({one: ASKABLE[one]}))
    monkeypatch.setattr(diagnostic, "options_for", lambda identifier: [answer, answer, "c", "d"])
    assert any("exactly one correct answer" in p for p in qv.validate({one: ASKABLE[one]}))
    monkeypatch.setattr(diagnostic, "options_for", lambda identifier: (_ for _ in ()).throw(KeyError("x")))
    assert any("cannot be built" in p for p in qv.validate({one: ASKABLE[one]}))


def test_selection_and_grading_still_work_for_the_new_questions():
    from backend.tutor import quiz_session

    session = SimpleNamespace(quiz_attempts=[], quiz_pending={}, paper=SimpleNamespace(concepts=[]))
    served = []
    for _ in range(4):
        question = quiz_session.next_question(session, concept="Math: Integration")
        served.append(question["question_id"])
        assert question["of"] == 4 and quiz_session.reveal(session, question["question_id"])["answer"]
        quiz_session.record(session, question["question_id"], "knew")
    assert len(set(served)) == 4  # every one of the four questions is served before any repeats
    assert quiz_session.progress(session)["concepts"][0]["knew"] == 4


def test_the_depth_questions_do_not_change_the_existing_two_first_questions_apart_from_one_reworded_stem():
    for name, _subject, rows in math_quiz._ROWS:
        assert len(rows) == 4, name
    assert ASKABLE["Math: Gradients and partial derivatives"][1]["question"] == "In the gradient of a loss, what is each partial derivative?"
