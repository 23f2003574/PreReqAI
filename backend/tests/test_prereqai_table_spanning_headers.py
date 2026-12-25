"""A group header printed over repeated sub-columns names every column of its group (audit 28 Dec 2026): Mixtral's Table 4 puts "French", "German", ... over "Arc-c HellaS MMLU"
and chain-of-thought's Table 3 puts "SingleOp", ... over "standard CoT"; the rows read "column 2: 58.2%", so a French figure could not be found and English Arc-c answered for it."""
import pytest

from backend.evidence import _spanning_header, table_row_passages
from backend.pipeline import ResearchPaperPipeline

pytestmark = pytest.mark.prereqai


@pytest.fixture(scope="module")
def papers():
    return {name: ResearchPaperPipeline().run(f"backend/prereqai_eval/benchmark/pdfs/{name}.pdf").paper for name in ("mixtral", "chain-of-thought", "dpo")}


def row(paper, table, label):
    return next(p for p in table_row_passages(paper) if p["table"] == table and p["row_label"] == label)


def test_a_language_group_names_its_benchmark_columns(papers):
    sentence = row(papers["mixtral"], "4", "Mixtral 8x7B")["sentence"]
    assert "French Arc-c: 58.2%" in sentence and "German MMLU:" in sentence and "Active Params: 13B" in sentence and "column" not in sentence.split(" row ", 1)[1]


def test_condition_sub_columns_are_named_by_their_benchmark(papers):
    sentence = row(papers["chain-of-thought"], "3", "UL2 20B")["sentence"]
    assert "SingleOp (standard): 24.9; SingleOp (CoT): 27.2" in sentence
    assert "First choice Layer 15: 27.9%" in row(papers["mixtral"], "5", "ArXiv")["sentence"]


def test_single_row_and_transposed_headers_are_unchanged(papers):
    assert "MMLU: 70.6%" in row(papers["mixtral"], "2", "Mixtral 8x7B")["sentence"]
    assert row(papers["mixtral"], "3", "MMLU (MCQ in 57 subjects)")["sentence"].endswith("LLaMA 2 70B: 69.9%; GPT-3.5: 70.0%; Mixtral 8x7B: 70.6%")
    assert "GSM8K (standard / CoT): 17.9 56.9" in row(papers["chain-of-thought"], "2", "PaLM 540B")["sentence"]
    assert all(_spanning_header([list(r) for r in t.rows]) is None for t in papers["dpo"].tables if t.rows and len(t.rows) >= 2)
