"""Table figures printed with an interval, a spread, an exponent or a footnote mark are ranked by their estimate, and a ranking names the cells it could not read."""
from types import SimpleNamespace

import pytest

from backend.tutor.rule_based_tutor import _cell_number, _shown_figure, _verdict_told
from backend.tutor.rule_based_tutor import RuleBasedTutor

pytestmark = pytest.mark.prereqai


@pytest.mark.parametrize("cell, number", [
    ("70.6%", 70.6), ("2.922e-4", 2.922e-4), ("2.922e\u22124", 2.922e-4), ("3.1 \u00d7 10^-4", 3.1e-4), ("0.643374 (0.639,0.647)", 0.643374), ("0.81 [0.79, 0.83]", 0.81),
    ("71.2 \u00b1 0.3", 71.2), ("88.5*", 88.5), ("1,024", 1024.0), ("\u22120.5", -0.5),
    ("17.9 56.9", None), ("17.9 (56.9)", None), ("3.2M", None), ("2021-22", None), ("4x4", None), ("n/a (3 runs)", None), ("-", None), ("", None),
])
def test_the_estimate_of_a_cell(cell, number):
    assert _cell_number(cell) == number


def test_a_small_gap_is_not_shown_as_zero():
    assert [_shown_figure(n) for n in (0.00219, 0.5, 12.351, 0.0)] == ["0.00219", "0.5", "12.35", "0"]


def _paper(rows):
    table = SimpleNamespace(rows=rows, label="1", caption="Table 1: Results.", detected=True, row_provenance=None, page_number=1)
    return SimpleNamespace(tables=[table], pages=[SimpleNamespace(page_number=1, text="Table 1: Results. " + " ".join(c for row in rows for c in row))])


def _ask(rows, question):
    import re

    def key(text):
        return " ".join(re.findall(r"[a-z0-9]+", str(text).lower()))

    superlative = re.search(r"(?P<best>best|highest)|(?P<worst>worst|lowest)|(?P<most>most|least)", question)
    return RuleBasedTutor._table_superlative_answer(_paper(rows), question, superlative, f" {key(question)} ", key)


def test_intervals_and_exponents_are_ranked():
    intervals = [["Experiment", "CPH", "DeepSurv", "RSF"], ["WHAS", "0.817 (0.814,0.821)", "0.862 (0.859,0.866)", "0.893 (0.891,0.896)"]]
    assert _ask(intervals, "Which method is best on WHAS?").startswith("RSF is highest on WHAS")
    exponents = [["Setting", "Linear", "GBSG", "METABRIC"], ["Rate", "2.922e-4", "0.154", "0.010"]]
    assert _ask(exponents, "Which dataset has the lowest Rate?").startswith("Linear is lowest on Rate")


def test_a_marked_winner_is_kept_and_an_unreadable_cell_is_named():
    rows = [["Model", "MNLI", "QNLI"], ["Alpha", "81.0", "80.1"], ["Beta", "88.5*", "85.0"], ["Gamma", "84.2", "90.1 91.3"]]
    assert _ask(rows, "Which model is best on MNLI?").startswith("Beta is highest on MNLI")
    partial = _ask(rows, "Which model is best on QNLI?")
    assert "among the 2 entries I could read" in partial and "Not ranked, because the cell is not a single number: Gamma." in partial


@pytest.mark.parametrize("question, verdict", [
    ("Is Beta better than Alpha on FID?", "Yes (lower is better here). "),
    ("Is Alpha better than Beta on FID?", "No (lower is better here). "),
    ("Is Alpha worse than Beta on FID?", "Yes (lower is better here). "),
    ("Is Alpha higher than Beta on FID?", "Yes. "),
    ("Is Beta lower than Alpha on FID?", "Yes. "),
])
def test_better_follows_the_direction_of_the_column(question, verdict):
    import re

    def key(text):
        return " ".join(re.findall(r"[a-z0-9]+", str(text).lower()))

    rows = {name: {"row_label": name, "sentence": f"Table 1 (Table 1: Results.) row {name}: FID: {value}"} for name, value in (("Alpha", 9.41), ("Beta", 3.17))}
    numbers = [(9.41, rows["Alpha"], "FID", "9.41"), (3.17, rows["Beta"], "FID", "3.17")]
    assert _verdict_told(question, numbers, ["Alpha", "Beta"], f" {key(question)} ", key) == verdict


def test_an_interval_printed_with_or_without_a_space_still_verifies():
    from backend.evidence import table_row_passages, verify_table_row

    rows = [["Experiment", "CPH", "RSF"], ["WHAS", "0.817 (0.814,0.821)", "0.893 (0.891,0.896)"]]
    paper = _paper(rows)
    paper.pages[0].text = "Table 1: Results. Experiment CPH RSF WHAS 0.817 (0.814, 0.821) 0.893\n(0.891, 0.896)"
    assert [verify_table_row(paper, p) for p in table_row_passages(paper)] == [True]


def test_a_results_table_is_ranked_before_a_table_of_settings():
    results = SimpleNamespace(rows=[["Experiment", "CPH", "RSF"], ["WHAS", "0.81", "0.89"]], label="1", caption="Table 1: Results.", detected=True, row_provenance=None, page_number=1)
    settings = SimpleNamespace(rows=[["Hyper-parameter", "WHAS", "GBSG"], ["Nodes", "48", "8"], ["Dropout", "0.147", "0.661"]], label="3", caption="Table 3: Experimental Hyper-parameters.", detected=True, row_provenance=None, page_number=1)
    text = "Table 1: Results. Experiment CPH RSF WHAS 0.81 0.89 Table 3: Experimental Hyper-parameters. Hyper-parameter WHAS GBSG Nodes 48 8 Dropout 0.147 0.661"
    paper = SimpleNamespace(tables=[results, settings], pages=[SimpleNamespace(page_number=1, text=text)])
    import re

    def key(t):
        return " ".join(re.findall(r"[a-z0-9]+", str(t).lower()))

    def ask(question):
        m = re.search(r"(?P<best>best|highest)|(?P<worst>worst|lowest)|(?P<most>most|least)", question)
        return RuleBasedTutor._table_superlative_answer(paper, question, m, f" {key(question)} ", key)

    assert ask("Which method is best on WHAS?").startswith("RSF is highest on WHAS in Table 1")
    assert "Table 3" in ask("Which dataset has the highest Nodes?")
