"""A question that names the paper's model with its size keeps the paper's sentences about that model (audit 28 Dec 2026): "How many parameters does Mixtral 8x7B have?" got
"I could not find a passage", although "How many parameters does Mixtral have?" quotes the 47B / 13B sentences: the paper's sentences say "Mixtral", not "Mixtral 8x7B". A size
the paper never prints ("Mixtral 8x22B") and another model ("GPT-4") still get nothing."""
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


@pytest.mark.parametrize("question, expected", [
    ("How many parameters does Mixtral 8x7B have?", "47B parameters"),
    ("How many experts does Mixtral 8x7B use per token?", "two experts"),
    ("What is the context size of Mixtral 8x7B?", "context size of 32k tokens"),
])
def test_the_sized_name_of_the_papers_model_is_answered(ask, question, expected):
    assert expected in ask(question)


@pytest.mark.parametrize("question", ["How many parameters does Mixtral 8x22B have?", "How many parameters does GPT-4 have?"])
def test_another_size_or_model_gets_no_mixtral_figure(ask, question):
    answer = ask(question)
    assert "47B" not in answer and "13B" not in answer
