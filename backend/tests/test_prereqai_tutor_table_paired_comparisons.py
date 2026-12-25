"""Paired cells are compared condition by condition (audit 28 Dec 2026): "Which scores higher on GSM8K, PaLM 540B or LaMDA 137B?" gave LaMDA's "6.5 (standard) and 14.3 (CoT)" alone,
because a cell of two numbers is not one number. A condition the question names is the only one compared."""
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


def test_the_named_condition_is_compared(ask):
    answer = ask("chain-of-thought", "Which scores higher on GSM8K, PaLM 540B or LaMDA 137B with chain of thought?")
    assert "GSM8K (CoT): 56.9" in answer and "GSM8K (CoT): 14.3" in answer and "17.9" not in answer and answer.endswith("PaLM 540B is higher.")


def test_each_condition_is_compared_when_none_is_named(ask):
    answer = ask("chain-of-thought", "Which scores higher on GSM8K, PaLM 540B or LaMDA 137B?")
    assert "(standard): 17.9" in answer and "(standard): 6.5" in answer and "PaLM 540B is higher with standard." in answer and "PaLM 540B is higher with CoT." in answer


def test_a_condition_the_table_lacks_is_not_compared(ask):
    # PaLM 540B's "+ ext. calc" row is printed in Table 1 (recovered 25 Dec 2026), so the condition is asked of PaLM 62B, which no table gives with a calculator
    assert "cannot compare" in ask("chain-of-thought", "Which scores higher on GSM8K, PaLM 62B or LaMDA 137B with an external calculator?")


def test_single_value_comparisons_are_unchanged(ask):
    assert ask("mixtral", "Which model scores higher on MMLU, Mixtral 8x7B or LLaMA 2 70B?").endswith("70.6% (Table 2, page 4); LLaMA 2 70B, MMLU: 69.9% (Table 2, page 4). Mixtral 8x7B is higher.")
