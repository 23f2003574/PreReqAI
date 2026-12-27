"""Results-table figures reach the tutor's answer (audit 26 Dec 2026, a Dec 24 carry-over): retrieval.table_search found Table 2's "Mixtral 8x7B ... MMLU: 70.6% ... GSM8K: 74.4%"
row, yet "What does Mixtral 8x7B score on MMLU?" got "I could not find a passage" and "What is the GSM8K accuracy of Mixtral 8x7B?" a concept-registry refusal. A question naming
a row and a column of a verified table row gets that cell, with a citation of the row."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app

pytestmark = pytest.mark.prereqai


@pytest.fixture(scope="module")
def ask(tmp_path_factory):
    patch = pytest.MonkeyPatch()
    patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
    patch.delenv("PREREQAI_PROFILE_DIR", raising=False)
    client = TestClient(app, base_url="http://localhost")
    sessions = {}
    for name in ("mixtral", "dpo"):
        with open(f"backend/prereqai_eval/benchmark/pdfs/{name}.pdf", "rb") as handle:
            sessions[name] = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]
    yield lambda paper, question: client.post(f"/api/session/{sessions[paper]}/question", json={"question": question}).json()["responses"][0]
    patch.undo()


@pytest.mark.parametrize("question, value, row, column", [
    ("What does Mixtral 8x7B score on MMLU?", "70.6%", "Mixtral 8x7B", "MMLU"),
    ("What is the GSM8K accuracy of Mixtral 8x7B?", "74.4%", "Mixtral 8x7B", "GSM8K"),
    ("What is the WinoG score of LLaMA 2 70B?", "80.4%", "LLaMA 2 70B", "WinoG"),
])
def test_a_named_row_and_column_get_the_cell_with_a_table_citation(ask, question, value, row, column):
    response = ask("mixtral", question)
    assert response["answer"].startswith(f"{value}: Table 2 (page 4), row {row}, column {column}.")
    cited = [c for c in response["citations"] if c.get("table") == "2"]
    assert cited and value in cited[0]["quote"] and row in cited[0]["quote"]


def test_a_benchmark_name_alone_keeps_its_own_answer(ask):
    answer = ask("mixtral", "What is GSM8K?")["answer"]
    assert "Table 2 (page 4), row" not in answer and not answer.startswith(("74.4%", "69.6%"))


def test_a_benchmark_the_tables_lack_gets_no_figure(ask):
    answer = ask("mixtral", "What does Mixtral score on SQuAD?")["answer"]
    assert ", row " not in answer and "%:" not in answer[:12]


@pytest.mark.parametrize("question", ["What is the KL coefficient?", "What sampling temperature is used?", "What is beta in DPO?"])
def test_dpo_setting_questions_do_not_take_the_table_route(ask, question):
    assert ", row " not in ask("dpo", question)["answer"][:80]
