""""Which is best on GSM8K?" and "Which model benefits most from chain of thought on GSM8K?" are answered from the paper's results table (audit 28 Dec 2026): they fell back to
quotations or the definition of chain of thought. Settings are never ranked together, ties name every model, and a benchmark no table has is not answered from a table."""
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
    for name in ("mixtral", "chain-of-thought"):
        with open(f"backend/prereqai_eval/benchmark/pdfs/{name}.pdf", "rb") as handle:
            sessions[name] = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]

    def asking(paper, question):
        return client.post(f"/api/session/{sessions[paper]}/question", json={"question": question}).json()["responses"][0]
    yield asking
    patch.undo()


def test_the_best_and_worst_model_on_a_benchmark(ask):
    best = ask("mixtral", "Which is best on GSM8K?")
    assert best["answer"] == "Mixtral 8x7B is highest on GSM8K in Table 2 (page 4), at 74.4%, among the 6 models it lists." and best["citations"]
    assert ask("mixtral", "Which model is worst on GSM8K?")["answer"].startswith("LLaMA 2 7B is lowest on GSM8K in Table 2 (page 4), at 16.0%")


def test_settings_are_ranked_apart(ask):
    answer = ask("chain-of-thought", "Which is best on GSM8K?")["answer"]
    assert "Codex is highest on GSM8K with CoT in Table 2 (page 21), at 63.1" in answer and "Codex is highest on GSM8K with standard in Table 2 (page 21), at 19.7" in answer
    only = ask("chain-of-thought", "Which is best on GSM8K with chain of thought?")["answer"]
    assert "with CoT" in only and "with standard" not in only


def test_the_model_that_benefits_most(ask):
    assert ask("chain-of-thought", "Which model benefits most from chain of thought on GSM8K?")["answer"].startswith(
        "Codex benefits most from CoT on GSM8K in Table 2 (page 21): Codex from 19.7 to 63.1 (+43.4)")
    assert ask("chain-of-thought", "Which model benefits most from chain of thought on SingleOp?")["answer"].startswith("PaLM 8B benefits most from CoT on SingleOp in Table 3")


def test_what_the_tables_cannot_rank(ask):
    assert "does not show which model benefits most" in ask("mixtral", "Which model benefits most from chain of thought on MMLU?")["answer"]
    assert "highest on" not in ask("mixtral", "Which is best on TruthfulQA-XYZ?")["answer"]
    assert ask("mixtral", "Which is better on MMLU, Mixtral 8x7B or GPT-3.5?")["answer"].endswith("Mixtral 8x7B is higher.")
