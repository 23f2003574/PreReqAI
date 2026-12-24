"""The table answer never reads the row-label column as a result (audit 27 Dec 2026): "Which model scores higher on MMLU, Mixtral 8x7B or LLaMA 2 70B?" answered "13B: Table 2
(page 4), row Mixtral 8x7B, column Model": the word "model" matched the label column's header and the model's size was given as its score."""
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
    yield lambda question: client.post(f"/api/session/{session}/question", json={"question": question}).json()["responses"][0]["answer"]
    patch.undo()


@pytest.mark.parametrize("question, start", [("What is the MMLU score of Mixtral 8x7B?", "70.6%: Table 2"), ("What is Mixtral 8x7B's accuracy on Arc-c?", "59.7%: Table 2"),
                                             ("What is the GSM8K accuracy of Mixtral 8x7B?", "74.4%: Table 2")])
def test_benchmark_cells_are_unchanged(ask, question, start):
    assert ask(question).startswith(start)


@pytest.mark.parametrize("question", ["Which model scores higher on MMLU, Mixtral 8x7B or LLaMA 2 70B?", "What is the model size of Mixtral 8x7B?",
                                      "Which method does Mixtral 8x7B use on MMLU?", "What is the size of the LLaMA 2 70B model?"])
def test_the_label_column_and_the_size_are_never_a_result(ask, question):
    answer = ask(question)
    assert "column Model" not in answer and not answer.startswith(("13B:", "70B:", "7B:"))
