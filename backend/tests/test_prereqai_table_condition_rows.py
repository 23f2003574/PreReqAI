"""Sub-rows that give one prompting condition of the model above them keep that model (audit 28 Dec 2026): chain-of-thought's Table 1 prints "LaMDA 137B Standard", then a row with
no label whose first cell reads "Chain of thought 14.3 (+7.8)", then "+ ext. calc"; the chain-of-thought rows were dropped and "+ ext. calc" named no model."""
import pytest

from backend.evidence import table_row_passages, verify_table_row
from backend.pipeline import ResearchPaperPipeline

pytestmark = pytest.mark.prereqai


@pytest.fixture(scope="module")
def papers():
    return {name: ResearchPaperPipeline().run(f"backend/prereqai_eval/benchmark/pdfs/{name}.pdf").paper for name in ("chain-of-thought", "mixtral")}


def rows(paper, table):
    return {p["row_label"]: p for p in table_row_passages(paper) if p["table"] == table}


def test_each_condition_is_a_row_of_its_model(papers):
    table = rows(papers["chain-of-thought"], "1")
    assert table["LaMDA 137B (chain of thought)"]["sentence"].endswith("row LaMDA 137B (chain of thought): GSM8K: 14.3; SVAMP: 37.5; ASDiv: 46.6; AQuA: 20.6; MAWPS: 57.9")
    assert "GSM8K: 17.8;" in table["LaMDA 137B (+ ext. calc)"]["sentence"] and "GSM8K: 6.5;" in table["LaMDA 137B (standard)"]["sentence"]
    assert "Prompting" not in table["UL2 20B (standard)"]["sentence"].split(" row ", 1)[1]
    assert all(verify_table_row(papers["chain-of-thought"], table[label]) for label in ("LaMDA 137B (chain of thought)", "LaMDA 137B (+ ext. calc)", "UL2 20B (standard)"))


def test_tables_without_condition_rows_are_unchanged(papers):
    assert "GSM8K (standard / CoT): 6.5 14.3" in rows(papers["chain-of-thought"], "2")["LaMDA 137B"]["sentence"]
    assert "MMLU: 70.6%" in rows(papers["mixtral"], "2")["Mixtral 8x7B"]["sentence"]
