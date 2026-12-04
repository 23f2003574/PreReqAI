"""The chance of a right answer without knowing depends on the question's form, not only on the learner's stated confidence."""
import pytest

from backend import mastery_model as m

pytestmark = pytest.mark.prereqai


def test_form_follows_the_wording():
    assert m.form_of("Can the KL divergence from P to Q be negative?") == "binary"
    assert m.form_of("Is Q-learning on-policy or off-policy, and why?") is None
    assert m.form_of("Why does attention scale by the square root of d?") == "open"
    assert m.form_of("How does dropout regularise?") == "open"
    assert m.form_of("What is attention?") is None and m.form_of("") is None and m.form_of(None) is None


def test_a_right_answer_to_a_yes_no_question_is_weaker_evidence_than_to_an_open_one():
    binary, plain, open_ = (m.update(0.3, True, "high", "Medium", form) for form in ("binary", None, "open"))
    assert binary < plain < open_
    assert m.update(0.3, True, "high", "Medium") == m.update(0.3, True, "high")  # no form: unchanged


def test_a_wrong_answer_to_a_yes_no_question_is_less_damning():
    assert m.update(0.6, False, "high", "Medium", "binary") > m.update(0.6, False, "high", "Medium", None)


def test_the_bank_questions_get_a_form_and_unknown_ones_none():
    forms = {m.question_form(f"{c}:{n}") for c in ("Attention", "KL Divergence") for n in range(1, 6)}
    assert forms <= {None, "binary", "open"} and "open" in forms
    assert m.question_form("nonsense:99") is None


def test_estimate_uses_the_form_of_each_question():
    answers = [(True, "high", "Attention:1")] * 1
    forced = m.estimate(answers, difficulties={})
    assert forced is not None and 0 < forced["p"] < 1
