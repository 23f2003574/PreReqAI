"""An equation the PDF's text layer garbled (doubled glyphs, brace residue, prose) is flagged, kept as it was read, and not used as evidence for a quiz question or a recommended skill.
The detector is provisional: it was set on the DPO and Mixtral benchmark papers (the only two of the six sample papers that have equations). Cases from those papers, read by an AI assistant (15 Dec 2026 audit)."""
import pytest

from backend.parsing import equation_structure as structure
from backend.parsing.math_subtopics import analyse
from backend.platform import platform
from backend.session import session_manager
from backend.tutor.paper_quiz import _equations

pytestmark = pytest.mark.prereqai

PDFS = "backend/prereqai_eval/benchmark/pdfs/"
GARBLED_DPO = {6, 8, 10, 11, 20}  # the five reproduced in the 15 Dec audit
CLEAN_DPO = {1, 2, 3, 4, 5, 7, 9, 12, 15, 16, 17, 18, 19, 21, 22, 24, 25, 26, 28, 29, 30}


@pytest.fixture(scope="module")
def papers():
    return {name: session_manager.get(platform.analyze(f"{PDFS}{name}.pdf")["session_id"]) for name in ("dpo", "mixtral")}


def test_the_five_reproduced_dpo_equations_are_flagged_with_a_reason(papers):
    flagged = {e.equation_id: e for e in papers["dpo"].paper.equations if e.quality == "garbled"}
    assert GARBLED_DPO <= set(flagged) and all(flagged[i].quality_notes for i in GARBLED_DPO)


def test_clean_dpo_and_mixtral_equations_are_not_flagged(papers):
    dpo = {e.equation_id: e for e in papers["dpo"].paper.equations}
    assert all(dpo[i].quality == "ok" for i in CLEAN_DPO)
    assert [e.quality for e in papers["mixtral"].paper.equations] == ["ok"] * 3


def test_the_extracted_expression_is_kept_unchanged_for_a_flagged_equation(papers):
    six = next(e for e in papers["dpo"].paper.equations if e.equation_id == 6)
    assert "yy22" in six.expression and six.rendered


@pytest.mark.parametrize("expression", ["((yy22||xx))", "Σ y (πref(y | x) exp)/(|) =π(y|x) {z", "= [ where ˆ rθ(x, y) [ increase likelihood of yw"])
def test_each_kind_of_garbling_is_detected(expression):
    assert structure.garble_signs(expression)


@pytest.mark.parametrize("expression", ["r(x, y) = β log (πr(y | x))/(πref(y | x)) + β log Z(x)", "G(x) := Softmax(TopK(x · Wg))", "max π Ex∼D,y∼π r(x, y) −βDKL π(y|x)||πref(y|x)", "y = exp(x) log log x"])
def test_ordinary_notation_is_not_flagged(expression):
    assert structure.garble_signs(expression) == []


def test_a_session_saved_before_the_check_is_judged_from_its_expression(papers):
    old = next(e for e in papers["dpo"].paper.equations if e.equation_id == 6)
    old = type(old)(equation_id=1, expression=old.expression, section="s")
    assert old.quality == "" and not structure.is_reliable(old)


def test_a_flagged_equation_is_no_evidence_for_a_skill_or_a_quiz_question(papers):
    paper = papers["dpo"].paper
    used = {q["equation_id"] for t in analyse(paper.equations) for q in t["equations"]}
    assert not used & GARBLED_DPO and used
    asked = {int(q["question_id"].split("~")[1].split(":")[0]) for q in _equations(papers["dpo"])}
    assert not asked & GARBLED_DPO
