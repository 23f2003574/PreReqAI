"""A word of a table question that qualifies the benchmark must be in the figure given for it (audit 28 Dec 2026): "What does Mixtral 8x7B score on French Arc-c?" got the English
Arc-c 59.7% of Table 2, and "with an external calculator" got the standard / chain-of-thought pair. A qualifier no row or column carries is said, not dropped."""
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
    yield lambda paper, question: client.post(f"/api/session/{sessions[paper]}/question", json={"question": question}).json()["responses"][0]["answer"]
    patch.undo()


def test_a_qualified_benchmark_gets_its_own_column(ask):
    answer = ask("mixtral", "What does Mixtral 8x7B score on French Arc-c?")
    assert answer.startswith("58.2%: Table 4") and "59.7%" not in answer
    assert ask("chain-of-thought", "What does LaMDA 137B score on GSM8K with an external calculator?").startswith("17.8: Table 1")
    assert ask("chain-of-thought", "What does LaMDA 137B score on GSM8K with chain of thought?").startswith("14.3 (CoT): Table 2")


def test_a_qualifier_no_table_has_is_said_not_dropped(ask):
    answer = ask("mixtral", "What does Mixtral 8x7B score on Japanese MMLU?")
    assert "japanese" in answer and "70.6%" not in answer
    # PaLM 540B's "+ ext. calc" row is printed in Table 1 (recovered 25 Dec 2026); PaLM 62B has no such row in any table
    answer = ask("chain-of-thought", "What does PaLM 62B score on GSM8K with an external calculator?")
    assert "external calculator" in answer and "9.6" not in answer and "29.9" not in answer


def test_unqualified_questions_are_unchanged(ask):
    assert ask("mixtral", "What does Mixtral 8x7B score on MMLU?").startswith("70.6%: Table 2")
    assert ask("chain-of-thought", "How does PaLM 540B do on SVAMP?").startswith("69.4 (standard) and 79.0 (CoT): Table 2")
