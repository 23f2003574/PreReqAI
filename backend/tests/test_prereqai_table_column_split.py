"""Tightly set table columns are split (audit 24 Dec 2026): in Mixtral's Table 2 the header "MMLU HellaS WinoG PIQA" and the Mixtral 8x7B figures "83.6% 83.1% 59.7% 30.6%" sat closer
than the cell gap, so one cell held four columns and "What does Mixtral 8x7B score on MMLU?" could not be answered from the row. A cell is split only where every word lies inside one of
the table's columns; labels, wrapped phrases and the other papers' tables are unchanged."""
import pymupdf
import pytest
from fastapi.testclient import TestClient

from backend import retrieval
from backend.evidence import table_row_passages
from backend.main import app
from backend.parsing.geometry_tables import _split_spanning, table_below_or_above
from backend.session import session_manager

pytestmark = pytest.mark.prereqai
PDFS = "backend/prereqai_eval/benchmark/pdfs/{}.pdf"


@pytest.fixture(scope="module")
def papers(tmp_path_factory):
    patch = pytest.MonkeyPatch()
    patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
    patch.setenv("PREREQAI_CACHE_DIR", str(tmp_path_factory.mktemp("cache")))  # parsed fresh, never from an analysis cached before this change
    patch.delenv("PREREQAI_PROFILE_DIR", raising=False)
    client = TestClient(app, base_url="http://localhost")
    found = {}
    for name in ("mixtral", "dpo", "chain-of-thought"):
        with open(PDFS.format(name), "rb") as handle:
            session = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]
        found[name] = session_manager.get(session).paper
    yield found
    patch.undo()


def _table(paper, label):
    return next(t for t in paper.tables if str(t.label) == label)


def test_every_benchmark_has_its_own_header_and_figure(papers):
    rows = _table(papers["mixtral"], "2").rows
    assert rows[0][2:] == ["MMLU", "HellaS", "WinoG", "PIQA", "Arc-e", "Arc-c", "NQ", "TriQA", "HumanE", "MBPP", "Math", "GSM8K"]
    mixtral = next(row for row in rows if row[0] == "Mixtral 8x7B")
    assert mixtral[2:] == ["70.6%", "84.4%", "77.2%", "83.6%", "83.1%", "59.7%", "30.6%", "71.5%", "40.2%", "60.7%", "28.4%", "74.4%"]
    assert all(len(row) == len(rows[0]) for row in rows)


@pytest.mark.parametrize("question, cell", [("What does Mixtral 8x7B score on MMLU?", "MMLU: 70.6%"), ("What is Mixtral's GSM8K accuracy?", "GSM8K: 74.4%"),
                                            ("What does LLaMA 2 70B score on WinoG?", "WinoG: 80.4%")])
def test_a_benchmark_question_finds_the_row_with_its_own_value(papers, question, cell):
    found = retrieval.table_search(papers["mixtral"], question)
    assert any(cell in row["sentence"] and row["table"] == "2" for row in found)


def test_the_row_passage_names_each_benchmark_once(papers):
    row = next(p for p in table_row_passages(papers["mixtral"]) if p["table"] == "2" and p["row_label"] == "Mixtral 8x7B")
    assert "MMLU: 70.6%" in row["sentence"] and "HellaS: 84.4%" in row["sentence"] and "MMLU HellaS" not in row["sentence"]


def test_the_parameter_table_and_the_dpo_tables_are_unchanged(papers):
    assert _table(papers["mixtral"], "1").rows[:3] == [["Parameter", "Value"], ["dim", "4096"], ["n_layers", "32"]]
    assert ["MMLU (MCQ in 57 subjects)", "69.9%", "70.0%", "70.6%"] in _table(papers["mixtral"], "3").rows
    assert all(len({len(r) for r in t.rows}) == 1 for t in papers["dpo"].tables if t.rows)


def test_a_wrapped_label_or_a_phrase_is_kept_whole(papers):
    prior = next(row for row in _table(papers["chain-of-thought"], "1").rows if row[0].startswith("Prior best"))
    assert prior[0] == "Prior best"


def test_a_cell_whose_word_straddles_two_columns_is_kept():
    columns = [(0.0, 50.0), (60.0, 100.0), (110.0, 150.0)]
    straddling = [(30.0, 0.0, 130.0, 10.0, "Average"), (131.0, 0.0, 145.0, 10.0, "score")]  # "Average" lies half outside every column
    run = [[(30.0, 145.0, "Average score", 0.0, 10.0)]]
    assert _split_spanning(run, columns, straddling) == run
    inside = [(62.0, 0.0, 90.0, 10.0, "70.6%"), (112.0, 0.0, 140.0, 10.0, "84.4%")]
    assert [c[2] for c in _split_spanning([[(62.0, 140.0, "70.6% 84.4%", 0.0, 10.0)]], columns, inside)[0]] == ["70.6%", "84.4%"]


def test_the_geometry_reader_splits_the_mixtral_table_directly():
    page = pymupdf.open(PDFS.format("mixtral"))[3]
    words = [(w[0], w[1], w[2], w[3], w[4]) for w in page.get_text("words")]
    caption = next(b for b in page.get_text("blocks") if b[4].startswith("Table 2"))
    rows, _ = table_below_or_above(words, caption[:4], page.rect.width)
    assert "MMLU" in rows[0] and "GSM8K" in rows[0]
