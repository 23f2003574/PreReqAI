"""Questions about the paper as a whole (audit 26 Dec 2026): "What is the main contribution of this paper?" answered "not in the concept registry" on the Mixtral paper and
"What problem does this paper address?" found no passage. The paper's own summary of itself is its abstract, so these are answered with its sentences, cited."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app

pytestmark = pytest.mark.prereqai
QUESTIONS = ["What is the main contribution of this paper?", "What problem does this paper address?", "What does the paper propose?"]


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    patch = pytest.MonkeyPatch()
    patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
    patch.delenv("PREREQAI_PROFILE_DIR", raising=False)
    yield TestClient(app, base_url="http://localhost")
    patch.undo()


@pytest.mark.parametrize("paper, opening", [("mixtral", "We introduce Mixtral 8x7B"), ("dpo", "large-scale unsupervised language models"), ("chain-of-thought", "generating a chain of thought")])
@pytest.mark.parametrize("question", QUESTIONS)
def test_a_whole_paper_question_is_answered_from_the_abstract(client, paper, opening, question):
    with open(f"backend/prereqai_eval/benchmark/pdfs/{paper}.pdf", "rb") as handle:
        session = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]
    response = client.post(f"/api/session/{session}/question", json={"question": question}).json()["responses"][0]
    assert 'From section "Abstract"' in response["answer"] and opening in response["answer"] and response["citations"]


def test_a_concept_question_is_not_taken_for_a_summary_question(client):
    with open("backend/prereqai_eval/benchmark/pdfs/mixtral.pdf", "rb") as handle:
        session = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]
    answer = client.post(f"/api/session/{session}/question", json={"question": "What is a sparse mixture of experts?"}).json()["responses"][0]["answer"]
    assert answer.startswith("Mixture of Experts:")


def test_the_question_needs_no_of_this_paper_and_footnotes_are_not_quoted(client):
    with open("examples/prerequisites/sample-paper.pdf", "rb") as handle:
        session = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]
    for question in ("What is the main contribution?", "What problem does this paper solve?"):
        answer = client.post(f"/api/session/{session}/question", json={"question": question}).json()["responses"][0]["answer"]
        assert 'From section "Abstract"' in answer and "Equal contribution" not in answer and "Listing order" not in answer
