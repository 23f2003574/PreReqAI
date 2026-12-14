"""Prose the text layer puts on a display's lines is not part of the equation: a lead-in ending in a colon, and a line that starts a new sentence (also one that opens with a quotation mark). Real lines from DPO and GQA as extracted on 14 Dec 2026; the expected forms follow from the rule, not from a label set."""
import pytest

from backend.parsing.equation_extractor import looks_like_non_equation, trim_prose

pytestmark = pytest.mark.prereqai


@pytest.mark.parametrize("raw,expected", [
    ("(Substituting Eq. 17 into Eq. 16 we obtain: exp (β log Z(x)))/(exp (β log Z(x)) + 1)", "(exp (β log Z(x)))/(exp (β log Z(x)) + 1)"),
    ("r(x, y) = rϕ(x, y) -β(log πθ(y | x) -log πref(y | x)), and maximize using PPO [39].", "r(x, y) = rϕ(x, y) -β(log πθ(y | x) -log πref(y | x)), and maximize using PPO [39]."),  # the provisional label dpo-30 includes the clause
])
def test_a_prose_lead_in_is_cut_and_a_trailing_clause_is_left_for_review(raw, expected):
    assert trim_prose(raw) == expected


@pytest.mark.parametrize("formula", [
    "πr(y | x) = (1)/(Z(x)) πref(y | x) exp (r(x, y)) where Z(x) = Σ y πref(y | x)",
    "p∗(y1 ≻y2|x) = (exp (r∗(x, y1)))/(exp (r∗(x, y1)) + exp (r∗(x, y2)))",
    "LDPO(πθ; πref) = −E(x,yw,yl)∼D [ log σ ( β log (πθ(yw | x))/(πref(yw | x)) − β log (πθ(yl | x))/(πref(yl | x)) )]",
    "y = x and z = w",
])
def test_formulas_are_left_as_they_are(formula):
    assert trim_prose(formula) == formula and not looks_like_non_equation(formula)


def test_a_line_that_starts_a_quoted_sentence_is_not_an_equation():
    assert looks_like_non_equation("MQA with proportion α = 0.05. ‘Mean’ mean-pools")  # GQA: its only "equation" was this line
