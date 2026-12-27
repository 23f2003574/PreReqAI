"""Typed paper-quiz answers are graded by the term, not by its typography: an en dash, a leading article or a compound written as one word is the same answer
(audit 24 Dec 2026: "Bradley–Terry model", "the Bradley-Terry model" and "crossentropy" were graded as misses and recorded as evidence against mastery)."""
import pytest

from backend.tutor.paper_quiz import check, matches


@pytest.mark.parametrize("typed", ["Bradley–Terry model", "Bradley—Terry model", "Bradley‐Terry model", "the Bradley-Terry model", "The Bradley–Terry models",
                                   "a Bradley-Terry model", "Bradley-Terry model", "bradley terry model", "  Bradley -  Terry   model "])
def test_typography_and_a_leading_article_do_not_matter(typed):
    assert matches(typed, "Bradley-Terry model")


@pytest.mark.parametrize("typed", ["crossentropy", "cross-entropy", "Cross–Entropy", "cross entropy", "the cross entropy"])
def test_a_compound_written_as_one_word_is_the_same_term(typed):
    assert matches(typed, "cross entropy")


@pytest.mark.parametrize("typed, answer", [("Bradley Terry", "Bradley-Terry model"), ("entropy", "cross entropy"), ("bia", "bias"), ("the", "Bradley-Terry model"),
                                           ("a", "attention"), ("cross entropy loss", "cross entropy"), ("Terry Bradley model", "Bradley-Terry model"), ("", "cross entropy"),
                                           ("crossentropies", "cross entropy model")])
def test_a_missing_extra_or_different_word_is_still_wrong(typed, answer):
    assert not matches(typed, answer)


def test_the_article_alone_is_never_the_answer_to_a_real_term():
    assert not matches("the", "Bradley-Terry model") and not matches("an", "attention")


def test_check_grades_a_cloze_question_with_the_same_rules_and_keeps_aliases():
    question = {"kind": "cloze", "answer": "Bradley-Terry model", "aliases": ["BT model"]}
    assert check(question, "the Bradley–Terry model") and check(question, "the BT model")
    assert not check(question, "Bradley Terry") and not check(question, "   ")


def test_other_kinds_are_unchanged():
    assert check({"kind": "claim", "answer": "true"}, "yes") and not check({"kind": "claim", "answer": "true"}, "the true")
    assert check({"kind": "order", "answer": "b c a"}, "B, C, A")
