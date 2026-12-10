"""Table rows as quotable evidence: row-level passages from extracted cells, checked cell by cell against the page (backend/evidence.table_row_passages, verify_table_row, retrieval.table_search)."""
from types import SimpleNamespace

import pytest

from backend import retrieval
from backend.evidence import table_row_passages, verify_table_row
from backend.prereqai_eval import gate, retrieval_real


def _paper(rows, detected=True, label="3", page_text="Table 3 MMLU LLaMA 2 70B 69.9% GPT-3.5 70.0%"):
    table = SimpleNamespace(rows=rows, label=label, caption="Table 3: Comparison of models.", page_number=1, detected=detected)
    return SimpleNamespace(tables=[table], pages=[SimpleNamespace(page_number=1, text=page_text)], paragraphs=[], concepts=[])


ROWS = [["", "LLaMA 2 70B", "GPT-3.5"], ["MMLU", "69.9%", "70.0%"], ["Notes", "see text", "n/a"]]


def test_each_numeric_row_becomes_a_passage_with_table_id_row_label_cells_and_page():
    passages = table_row_passages(_paper(ROWS))
    assert len(passages) == 1  # the "Notes" row holds no number
    p = passages[0]
    assert p["kind"] == "table_row" and p["table"] == "3" and p["row_label"] == "MMLU" and p["page_number"] == 1
    assert "LLaMA 2 70B: 69.9%" in p["sentence"] and p["cells"] == ["MMLU", "69.9%", "70.0%"]
    assert verify_table_row(_paper(ROWS), p)


def test_a_table_without_found_rows_gives_nothing_and_a_cell_not_on_the_page_fails_verification():
    assert table_row_passages(_paper([], detected=False)) == [] and table_row_passages(_paper(ROWS, label="")) == []
    p = table_row_passages(_paper(ROWS))[0]
    assert not verify_table_row(_paper(ROWS, page_text="Table 3 MMLU 69.9%"), p)  # 70.0% is not on the page
    assert not verify_table_row(_paper(ROWS, label="9"), p)  # the cited table is not the paper's


def test_table_search_needs_the_rows_terms_and_ignores_a_question_about_prose():
    paper = _paper(ROWS)
    assert retrieval.table_search(paper, "What MMLU score does GPT-3.5 get compared with LLaMA 2 70B?")[0]["row_label"] == "MMLU"
    assert retrieval.table_search(paper, "Why do sparse experts help training?") == []
    assert retrieval.table_search(paper, "Which model does GPT-3.5 surpass on MMLU?") == []  # it asks for no figure: prose answers it and a row must not displace the prose
    assert retrieval.table_search(paper, "What score do the models in this comparison of models get?") == []  # the caption's words alone never admit a row


@pytest.fixture(scope="module")
def papers():
    return gate._real_papers({"mixtral", "mistral-7b", "gqa"})


def test_provisional_table_value_questions_are_retrieved_and_every_quotation_verifies(papers):
    data = retrieval_real.load(retrieval_real.TABLES)
    assert data["status"] == "ai_written_unreviewed" and len(data["questions"]) >= 5 and "PROVISIONAL" in data["provenance"]
    report = retrieval_real.evaluate(papers, data)
    hybrid, lexical = report["systems"]["hybrid"], report["systems"]["lexical"]
    assert sum(hybrid["outcomes"].values()) >= 5 and hybrid["quotations_verified"] == 1.0 and sum(lexical["outcomes"].values()) == 0


def test_existing_questions_are_ranked_exactly_as_before_when_table_rows_exist(papers, monkeypatch):
    data = retrieval_real.load()
    with_rows = retrieval_real.evaluate(papers, data)["systems"]["hybrid"]
    monkeypatch.setattr(retrieval, "table_search", lambda *a, **k: [])
    without = retrieval_real.evaluate(papers, data)["systems"]["hybrid"]
    assert (with_rows["recall_at_k"], with_rows["mrr"], with_rows["quotations_verified"]) == (without["recall_at_k"], without["mrr"], 1.0)
