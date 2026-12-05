"""The chance of a right answer without knowing comes from the item's actual answer space (format and options), never from its wording."""
import pytest

from backend import mastery_model as m
from backend.tutor import diagnostic

pytestmark = pytest.mark.prereqai


def test_the_stem_heuristic_is_gone():
    assert not hasattr(m, "form_of") and not hasattr(m, "question_form") and not hasattr(m, "BINARY_GUESS")


def test_true_false_and_ordering_items_have_their_own_answer_space():
    assert m.answer_space("claim~p1-0:1") == 2.0 and m.answer_space("order~p1-0:1") == 6.0
    assert m.answer_space("equation~x") is None and m.answer_space("nonsense:99") is None and m.answer_space(None) is None


def test_a_right_true_false_answer_is_weaker_evidence_than_the_default():
    tf, plain = m.update(0.3, True, "high", "Medium", 2.0), m.update(0.3, True, "high", "Medium")
    assert tf < plain and m.update(0.3, True, "high") == m.update(0.3, True, "high", "Medium", None)
    assert m.update(0.6, False, "high", "Medium", 2.0) > m.update(0.6, False, "high", "Medium", None)


def test_a_six_way_ordering_does_not_lower_the_confidence_based_guess():
    assert m.update(0.3, True, "medium", "Medium", 6.0) == m.update(0.3, True, "medium", "Medium", None)


def test_a_yes_no_looking_four_option_question_is_not_a_coin_flip():
    from backend.tutor.quiz_session import ASKABLE
    ids = [f"{c}:{n}" for c, items in list(ASKABLE.items())[:6] for n in range(1, len(items) + 1)]
    spaces = [m.answer_space(i) for i in ids]
    assert all(s is not None and 2.0 <= s <= 4.0 for s in spaces)
    for i in ids:
        assert m.answer_space(i) == 1.0 + min(len(diagnostic.distractor_pool(i)[0]), 3) + 0.5 * (3 - min(len(diagnostic.distractor_pool(i)[0]), 3))


def test_weak_distractors_raise_the_guess_floor(monkeypatch):
    monkeypatch.setattr(m, "_SPACE", {})
    monkeypatch.setattr(diagnostic, "distractor_pool", lambda identifier: (["only one related"], ["x", "y"], "answer"))
    assert m.answer_space("Attention:1") == 1.0 + 1 + 0.5 * 2 == 3.0
    assert m.update(0.3, True, "high", "Medium", 3.0) < m.update(0.3, True, "high", "Medium", 4.0)


def test_estimate_accepts_legacy_ids_without_format_and_never_raises():
    got = m.estimate([(True, "high", "Attention:1"), (True, "medium", "claim~a:1"), (False, "low", "unknown-id")], difficulties={})
    assert got is not None and 0 < got["p"] < 1


def test_new_attempts_record_the_item_format():
    import inspect
    from backend.tutor import paper_quiz
    assert '"format": "choice"' in inspect.getsource(diagnostic.grade) and '"format"' in inspect.getsource(paper_quiz.grade)
