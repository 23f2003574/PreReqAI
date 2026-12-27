"""A table row set so tightly that it reads as one cell keeps its place in the table (audit 28 Dec 2026): chain-of-thought's Table 1 (page 20) prints "GPT-3 175B Standard", then
"(text-davinci-002) Chain of thought 46.9 (+31.3) 68.9 (+3.2) ..." with its words closer than a cell gap. That line ended the table, so the GPT-3, Codex and PaLM 540B rows after
it were lost and "What does PaLM 540B score on MAWPS with an external calculator?" was refused although the paper prints 93.5."""
import pymupdf
import pytest
from fastapi.testclient import TestClient

from backend.evidence import table_row_passages, verify_table_row
from backend.main import app
from backend.parsing.geometry_tables import _dense_row, table_below_or_above
from backend.pipeline import ResearchPaperPipeline

pytestmark = pytest.mark.prereqai

COT = "backend/prereqai_eval/benchmark/pdfs/chain-of-thought.pdf"


@pytest.fixture(scope="module")
def paper():
    return ResearchPaperPipeline().run(COT).paper


def test_table_1_keeps_every_model_and_condition(paper):
    table = next(t for t in paper.tables if t.label == "1")
    assert len(table.rows) == 17
    rows = {p["row_label"]: p for p in table_row_passages(paper) if p["table"] == "1"}
    assert rows["GPT-3 175B (chain of thought)"]["sentence"].endswith("row GPT-3 175B (chain of thought): GSM8K: 46.9; SVAMP: 68.9; ASDiv: 71.3; AQuA: 35.8; MAWPS: 87.1")
    assert rows["Codex (+ ext. calc)"]["sentence"].endswith("GSM8K: 65.4; SVAMP: 77.0; ASDiv: 80.0; AQuA: 45.3; MAWPS: 93.3")
    assert rows["PaLM 540B (+ ext. calc)"]["sentence"].endswith("GSM8K: 58.6; SVAMP: 79.8; ASDiv: 72.6; AQuA: 35.8; MAWPS: 93.5")
    assert "LaMDA 137B (chain of thought)" in rows and not any(label.startswith("(") for label in rows)
    assert all(verify_table_row(paper, row) for row in rows.values() if not row["row_label"].startswith("Prior"))


def test_the_recovered_rows_hold_their_provenance(paper):
    page = pymupdf.open(COT)[19]
    words = [w[:5] for w in page.get_text("words")]
    caption = next(b for b in page.get_text("blocks") if b[4].startswith("Table 1:"))
    rows, provenance = table_below_or_above(words, caption[:4], page.rect.width)
    assert len(rows) == 17 and len(provenance) == 17
    assert all(len(row) == len(rows[0]) for row in rows)


def test_prose_and_sparse_lines_are_not_rows():
    line = lambda text: [(0.0, 300.0, text, 0.0, 10.0)]  # noqa: E731
    assert _dense_row(line("(code-davinci-002) Chain of thought 63.1 (+43.4) 76.4 (+6.5) 80.4 (+6.4)"))
    assert not _dense_row(line("The model reaches 46.9 on GSM8K and 68.9 on SVAMP after training for a long time."))
    assert not _dense_row(line("Results for 2 of 3 settings"))


def test_the_tutor_answers_from_a_recovered_row(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path))
    monkeypatch.delenv("PREREQAI_PROFILE_DIR", raising=False)
    client = TestClient(app, base_url="http://localhost")
    with open(COT, "rb") as handle:
        session = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]
    ask = lambda q: client.post(f"/api/session/{session}/question", json={"question": q}).json()["responses"][0]["answer"]  # noqa: E731
    assert ask("What does PaLM 540B score on MAWPS with an external calculator?").startswith("93.5: Table 1")
    assert ask("What does Codex score on GSM8K with an external calculator?").startswith("65.4: Table 1")
    assert ask("What does LaMDA 137B score on GSM8K with an external calculator?").startswith("17.8: Table 1")
    assert "PaLM 540B is higher" in ask("Which scores higher on GSM8K, PaLM 540B or LaMDA 137B with an external calculator?")
