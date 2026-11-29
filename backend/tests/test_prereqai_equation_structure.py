import json
from pathlib import Path
from types import SimpleNamespace as N

import pytest

from backend.parsing import equation_links, equation_structure as structure
from backend.prereqai_eval import gate
from backend.reporting.learning_report_generator import LearningReportGenerator

pytestmark = pytest.mark.prereqai
ITEMS = json.loads((Path(__file__).resolve().parents[1] / "prereqai_eval" / "fixtures" / "real_equations.json").read_text(encoding="utf-8"))["items"]
DPO_1 = "p∗(y1 ≻y2 | x) = (exp (r∗(x, y1)) .)/(exp (r∗(x, y1)) + exp (r∗(x, y2)))"


def test_the_sides_are_cut_at_the_first_relation_outside_brackets():
    assert structure.split("a(b = c) = d + e = f") == ("a(b = c)", "=", "d + e = f")
    assert structure.split("x ≈ y") == ("x", "≈", "y") and structure.split("L := sum_i l_i")[1] == ":="
    assert structure.split("max πθ E[r] − β D(π || πref)") == ("", "", "max πθ E[r] − β D(π || πref)")  # an objective has no sides: nothing is guessed
    assert structure.split("= 5") == ("", "", "= 5") and structure.split("x =") == ("", "", "x =")


def test_fractions_stray_dots_and_spaces_are_repaired_without_changing_the_meaning():
    assert structure.render("y = (1)/(Z(x)) f(x)") == "y = 1 / Z(x) f(x)"
    assert structure.render(DPO_1) == "p∗(y1 ≻y2 | x) = (exp (r∗(x, y1))) / (exp (r∗(x, y1)) + exp (r∗(x, y2)))"
    assert structure.render("a   +  b") == "a + b" and structure.render("(a + b)/(c + d)") == "(a + b) / (c + d)"


def test_operators_are_recognised_from_the_symbols_and_names_present():
    assert structure.operators_of("Z(x) = Σ y πref(y | x) exp(r(x, y) / β)") == ["sum", "exponential", "fraction"]
    assert {"expectation", "logarithm", "sigmoid"} <= set(structure.operators_of("L = −E(x,yw,yl)∼D log σ(r(x, yw) − r(x, yl))"))
    assert structure.operators_of("a + b") == []


def test_symbols_leave_out_function_names_and_big_operators_and_take_the_papers_words():
    assert structure.symbols_of("Z(x) = Σ y exp(β r(x, y))") == ["Z", "x", "y", "β", "r"]
    equation = structure.annotate(N(expression="y = β r"), [{"symbol": "β", "meaning": "a parameter controlling the deviation", "sentence": "where β is a parameter controlling the deviation.", "page_number": 4}])
    assert [s["symbol"] for s in equation.symbols] == ["y", "β", "r"] and equation.symbols[1]["meaning"] == "a parameter controlling the deviation" and "meaning" not in equation.symbols[0]


def test_a_definition_cut_at_a_comma_inside_brackets_is_completed_from_the_sentence_or_cut_back():
    sentence = "where yw and yl denotes the preferred and dispreferred completion amongst (y1, y2) respectively."
    start = sentence.index("the preferred")
    assert equation_links.complete_meaning(sentence, start, sentence.index(", y2")) == "the preferred and dispreferred completion amongst (y1, y2)"
    open_sentence = "where z denotes the value amongst (a, b"
    assert equation_links.complete_meaning(open_sentence, 15, len(open_sentence)) == "the value amongst"  # never closes: cut back, nothing invented
    assert equation_links.complete_meaning("where q is a vector, ", 11, 21) == "a vector"


def test_at_least_ninety_five_percent_of_real_equations_with_a_relation_are_split_into_two_balanced_sides():
    balanced = lambda text: text.count("(") == text.count(")") and text.count("[") == text.count("]")
    real = [item["expression"] for item in ITEMS if item["is_equation"]]
    with_relation = [(e, structure.split(e)) for e in real if structure.split(e)[1]]
    assert len(real) >= 40 and len(with_relation) >= 30
    good = sum(1 for _, (lhs, _, rhs) in with_relation if lhs and rhs and balanced(lhs) and balanced(rhs))
    assert good / len(with_relation) >= 0.95, (good, len(with_relation))


@pytest.fixture(scope="module")
def papers():
    return gate._real_papers(["dpo", "mixtral", "constitutional-ai", "gqa"])


def test_every_real_equation_carries_its_structure_and_the_summation_signs_are_recovered(papers):
    for paper in papers.values():
        for equation in paper.equations:
            assert equation.rendered and equation.rhs and equation.page_number is not None
            assert bool(equation.relation) == bool(equation.lhs)
    assert sum("sum" in e.operators for e in papers["dpo"].equations) >= 3
    assert any("Σ" in e.expression for e in papers["mixtral"].equations)


def test_no_glossary_meaning_in_the_real_papers_is_cut_inside_brackets_or_ends_on_a_dangling_word(papers):
    for paper in papers.values():
        for found in equation_links.link(paper).values():
            for item in found["symbols"]:
                meaning = item["meaning"]
                assert meaning.count("(") == meaning.count(")") and not meaning.endswith((",", ";", "respectively")), (item["symbol"], meaning)
    meanings = {item["symbol"]: item["meaning"] for item in equation_links.glossary(equation_links.link(papers["dpo"]))}
    assert meanings["yl"].endswith("(y1, y2)")


def test_the_report_shows_the_structure_with_its_page_and_section_as_evidence(papers):
    import copy

    report = LearningReportGenerator().generate(copy.deepcopy(papers["dpo"]))
    first = report["equations"][0]["structure"]
    assert first["relation"] == "=" and first["lhs"] and first["rhs"] and first["evidence"]["page_number"] and first["evidence"]["section"]
    assert any(s.get("meaning") for eq in report["equations"] for s in eq["structure"]["symbols"])
