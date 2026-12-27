"""A comparison is read from the table that holds every model it names (audit 28 Dec 2026): "Which is better on MMLU, Mixtral 8x7B or GPT-3.5?" took Table 2, which has no GPT-3.5
row, and gave Mixtral's figure alone; Table 3 gives both, a benchmark per row and a model per column. When no table has both, the answer says so."""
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
    with open("backend/prereqai_eval/benchmark/pdfs/mixtral.pdf", "rb") as handle:
        session = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]
    yield lambda question: client.post(f"/api/session/{session}/question", json={"question": question}).json()["responses"][0]
    patch.undo()


@pytest.mark.parametrize("question, figures", [("Which is better on MMLU, Mixtral 8x7B or GPT-3.5?", ("70.6% (Table 3", "70.0% (Table 3")),
                                               ("Which scores higher on MBPP, GPT-3.5 or Mixtral 8x7B?", ("60.7% (Table 3", "52.2% (Table 3"))])
def test_the_table_with_both_models_is_used(ask, question, figures):
    response = ask(question)
    assert all(f in response["answer"] for f in figures) and response["answer"].endswith("Mixtral 8x7B is higher.") and len(response["citations"]) >= 1


def test_a_table_with_both_models_in_rows_is_kept(ask):
    answer = ask("Which model scores higher on MMLU, Mixtral 8x7B or LLaMA 2 70B?")["answer"]
    assert "70.6% (Table 2" in answer and "69.9% (Table 2" in answer


def test_a_model_no_table_has_is_said(ask):
    answer = ask("Which is better on MMLU, Mixtral 8x7B or GPT-4?")["answer"]
    assert "cannot compare" in answer and "is higher" not in answer
