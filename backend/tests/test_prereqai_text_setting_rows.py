"""Settings held as words at the top of a table body (DeepSurv's Table 3: Optimizer, Activation) are data rows, not a second header line, so the columns keep their own names."""
from types import SimpleNamespace

import pytest

from backend.evidence import _spanning_header, table_row_passages, verify_table_row

pytestmark = pytest.mark.prereqai

SETTINGS = [
    ["Hyper-parameter", "Sim Linear", "Sim Nonlinear", "WHAS", "SUPPORT", "METABRIC", "Sim Treatment", "GBSG"],
    ["Optimizer", "sgd", "sgd", "adam", "adam", "adam", "adam", "adam"],
    ["Activation", "SELU", "ReLU", "ReLU", "SELU", "SELU", "SELU", "SELU"],
    ["Dropout", "0.375", "0.401", "0.147", "0.255", "0.160", "0.109", "0.661"],
]


def test_rows_of_words_do_not_join_the_column_names():
    table = SimpleNamespace(rows=SETTINGS, label="3", caption="Table 3: Settings", detected=True, row_provenance=None, page_number=1)
    passages = table_row_passages(SimpleNamespace(tables=[table], pages=[]))
    assert [p["row_label"] for p in passages] == ["Dropout"]
    assert passages[0]["headers"] == SETTINGS[0] and "WHAS: 0.147" in passages[0]["sentence"]


def test_alternating_words_in_labelled_rows_are_not_sub_columns():
    rows = [["Setting", "A", "B", "C", "D"], ["Optimizer", "sgd", "adam", "sgd", "adam"], ["Dropout", "0.1", "0.2", "0.3", "0.4"]]
    assert _spanning_header(rows) is None


def test_one_repeated_word_is_not_a_group_of_sub_columns():
    assert _spanning_header([["", "A", "B", "C", "D"], ["", "SELU", "SELU", "SELU", "SELU"], ["Dropout", "0.1", "0.2", "0.3", "0.4"]]) is None


def test_a_real_two_level_header_is_still_joined():
    rows = [["", "French", "", "German", ""], ["Model", "Arc", "MMLU", "Arc", "MMLU"], ["Alpha", "1.0", "2.0", "3.0", "4.0"]]
    assert _spanning_header(rows) == (["Model", "French Arc", "French MMLU", "German Arc", "German MMLU"], 2)


def test_a_label_that_lost_its_spaces_is_read_as_the_page_prints_it():
    rows = [["Setting", "SimLinear", "WHAS"], ["LearningRate", "0.01", "0.067"], ["Dropout", "0.375", "0.147"]]
    page = SimpleNamespace(page_number=1, text="Setting Sim Linear WHAS\nLearning Rate 0.01 0.067\nDropout 0.375 0.147")
    paper = SimpleNamespace(tables=[SimpleNamespace(rows=rows, label="1", caption="Table 1: Settings", detected=True, row_provenance=None, page_number=1)], pages=[page])
    passages = table_row_passages(paper)
    assert [p["row_label"] for p in passages] == ["Learning Rate", "Dropout"]
    assert passages[0]["headers"] == ["Setting", "Sim Linear", "WHAS"]
    assert all(verify_table_row(paper, p) for p in passages)


def test_a_label_the_page_does_not_hold_is_still_rejected():
    rows = [["Setting", "A"], ["BatchSize", "32"]]
    paper = SimpleNamespace(tables=[SimpleNamespace(rows=rows, label="1", caption="Table 1: Settings", detected=True, row_provenance=None, page_number=1)],
                            pages=[SimpleNamespace(page_number=1, text="Setting A\nLearning Rate 32")])
    assert [verify_table_row(paper, p) for p in table_row_passages(paper)] == [False]


def test_a_minus_sign_and_an_undecoded_glyph_do_not_reject_a_row():
    rows = [["Setting", "A", "B"], ["LearningRate(LR)", "2.922e\u22124", "1.0"], ["(cid:96)2 Reg", "1.999", "4.4"]]
    page = SimpleNamespace(page_number=1, text="Setting A B\nLearning Rate (LR) 2.922e-4 1.0\n\u21132 Reg 1.999 4.4")
    paper = SimpleNamespace(tables=[SimpleNamespace(rows=rows, label="1", caption="Table 1: Settings", detected=True, row_provenance=None, page_number=1)], pages=[page])
    passages = table_row_passages(paper)
    assert [p["row_label"] for p in passages] == ["Learning Rate (LR)", "\u21132 Reg"]
    assert all(verify_table_row(paper, p) for p in passages)
