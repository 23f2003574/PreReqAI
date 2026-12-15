"""The equation question shows the equation as the readable rendering, falls back to the expression as read, and never ends in the middle of a token. Equations from the DPO benchmark paper (15 Dec 2026 audit)."""
import pytest

from backend.models import Equation
from backend.platform import platform
from backend.session import session_manager
from backend.tutor.paper_quiz import _equations, _shown

pytestmark = pytest.mark.prereqai


@pytest.fixture(scope="module")
def dpo():
    return session_manager.get(platform.analyze("backend/prereqai_eval/benchmark/pdfs/dpo.pdf")["session_id"])


def test_dpo_equation_one_is_shown_as_its_clean_rendering(dpo):
    one = next(e for e in dpo.paper.equations if e.equation_id == 1)
    assert one.rendered and "(exp (r∗(x, y1)) .)/" in one.expression and "(exp (r∗(x, y1)) .)/" not in _shown(one)
    assert _shown(one) == " ".join(one.rendered.split())[:200] or _shown(one).endswith(" …")


def test_a_prompt_built_from_the_paper_uses_the_shown_form(dpo):
    prompts = {q["question_id"]: q["prompt"] for q in _equations(dpo)}
    assert prompts and all(" .)/" not in p for p in prompts.values())


def test_without_a_rendering_the_expression_as_read_is_shown():
    plain = Equation(equation_id=1, expression="a  =   b", section="s")
    assert _shown(plain) == "a = b"


def test_a_long_expression_is_cut_after_a_whole_token_and_marked():
    words = " ".join(f"term{i}" for i in range(80))
    shown = _shown(Equation(equation_id=1, expression=words, section="s", rendered=words))
    assert shown.endswith(" …") and len(shown) <= 203 and shown[:-2].split()[-1] in words.split()
