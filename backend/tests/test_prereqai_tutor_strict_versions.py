"""A model version is matched exactly (audit 29 Dec 2026): "What does GPT-3.5 score on GSM8K?" was offered the paper's GPT-3 175B rows, and "GPT-3.5 ... with chain of thought" was answered with
GPT-3 175B's 46.9, because the decimal point of the version was dropped and "GPT-3" read as the start of it. GPT-3 itself, however it is written, is still the paper's GPT-3."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.tutor.claim_support import assess

pytestmark = pytest.mark.prereqai


@pytest.fixture(scope="module")
def ask(tmp_path_factory):
    patch = pytest.MonkeyPatch()
    patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
    patch.delenv("PREREQAI_PROFILE_DIR", raising=False)
    client = TestClient(app, base_url="http://localhost")
    with open("backend/prereqai_eval/benchmark/pdfs/chain-of-thought.pdf", "rb") as handle:
        session = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]

    def answer(question):
        response = client.post(f"/api/session/{session}/question", json={"question": question}).json()["responses"][0]
        return response["answer"], response.get("citations") or []
    yield answer
    patch.undo()


@pytest.mark.parametrize("question", [
    "What does GPT-3.5 score on GSM8K?",
    "What does GPT-3.5 score on GSM8K with chain of thought?",
    "What does GPT-3.5 score on GSM8K with an external calculator?",
    "What does GPT-3.5 175B score on GSM8K?",
    "What does GPT-3.5-turbo score on GSM8K?",
    "What does GPT-4 score on GSM8K?",
    "What does GPT-2 score on GSM8K?",
])
def test_another_version_is_not_the_papers_gpt_3(ask, question):
    answer, citations = ask(question)
    assert "GPT-3 175B" not in answer and "GPT 175B" not in answer and not citations
    assert answer.startswith("I could not find a passage in this paper that answers that question")


@pytest.mark.parametrize("question, start", [
    ("What does GPT-3 175B score on GSM8K?", "15.6: Table 1 (page 20), row GPT-3 175B (standard), column GSM8K"),
    ("What does GPT3 175B score on GSM8K?", "15.6: Table 1 (page 20), row GPT-3 175B (standard), column GSM8K"),
    ("What does GPT 3 175B score on GSM8K?", "15.6 (standard) and 46.9 (CoT): Table 2 (page 21), row GPT 175B, column GSM8K"),
    ("What does GPT-3 score on GSM8K with chain of thought?", "46.9: Table 1 (page 20), row GPT-3 175B (chain of thought), column GSM8K"),
    ("What does GPT-3 175B score on GSM8K with chain of thought?", "46.9: Table 1 (page 20), row GPT-3 175B (chain of thought), column GSM8K"),
])
def test_gpt_3_in_any_spelling_is_the_papers_row(ask, question, start):
    assert ask(question)[0].startswith(start)


def test_a_family_with_a_whole_number_version_still_asks_which_row(ask):
    assert ask("What does GPT-3 score on GSM8K?")[0].startswith("The paper's tables have several rows that match: GPT-3 175B")


PASSAGES = [
    "Table 1 (Table 1: Chain of thought prompting outperforms standard prompting.) row GPT-3 175B (standard): GSM8K: 15.6; SVAMP: 65.7",
    "Table 1 (Table 1: Chain of thought prompting outperforms standard prompting.) row GPT-3 175B (chain of thought): GSM8K: 46.9; SVAMP: 68.9",
]


@pytest.mark.parametrize("claim, expected", [
    ("GPT-3 175B scores 46.9 on GSM8K with chain of thought.", "supported"),
    ("GPT-3.5 scores 46.9 on GSM8K with chain of thought.", "insufficient_evidence"),
    ("GPT-4 scores 46.9 on GSM8K with chain of thought.", "insufficient_evidence"),
    ("GPT-2 scores 15.6 on GSM8K.", "insufficient_evidence"),
])
def test_a_claim_about_another_version_is_not_checked_against_gpt_3_rows(claim, expected):
    assert assess(claim, PASSAGES)[0]["verdict"] == expected
