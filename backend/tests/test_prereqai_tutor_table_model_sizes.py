"""A model size the question names must be the row's (audit 28 Dec 2026): "What does Mixtral 8x22B score on MMLU?" got Mixtral 8x7B's 70.6%, because "Mixtral" begins exactly one row
label and the size after it was never compared. A family name with no size still finds its only row."""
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


@pytest.mark.parametrize("question", ["What does Mixtral 8x22B score on MMLU?", "What does LLaMA 2 34B score on MMLU?", "What does Mistral 13B score on MMLU?"])
def test_another_size_gets_no_figure(ask, question):
    answer = ask(question)
    assert answer.startswith("The paper's tables have no row for") and "%" not in answer


@pytest.mark.parametrize("question, start", [("What does Mixtral score on MMLU?", "70.6%: Table 2"), ("What does Mixtral 8x7B score on MMLU?", "70.6%: Table 2"),
                                             ("What does LLaMA 2 70B score on MMLU?", "69.9%: Table 2")])
def test_the_named_or_only_row_still_answers(ask, question, start):
    assert ask(question).startswith(start)
