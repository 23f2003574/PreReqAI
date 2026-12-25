"""A versioned family name finds the paper's row when the paper shortens it (audit 28 Dec 2026): chain-of-thought's Tables 2-5 print "GPT 175B" for the GPT-3 model the paper
names elsewhere, so "What does GPT-3 175B score on SingleOp?" was refused and the claim "GPT-3 175B scores 46.9 on GSM8K ..." matched no row; "LLaMA 2" listed "LLaMA 1 33B"
as one of its rows. A version the paper never names (GPT-4) and a mapping the passages give no evidence for are not matched."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.tutor.claim_support import assess

pytestmark = pytest.mark.prereqai

ROW = "Table 2 (Table 2: Standard prompting versus chain of thought prompting.) row GPT 175B: GSM8K (standard / CoT): 15.6 46.9; SVAMP (standard / CoT): 65.7 68.9"
NAMED = "We use GPT-3 175B via the OpenAI API."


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


def test_the_versioned_name_finds_the_shortened_row(ask):
    assert ask("chain-of-thought", "What does GPT-3 175B score on SingleOp with chain of thought?").startswith("88.8: Table 3 (page 21), row GPT 175B, column SingleOp (CoT)")
    assert ask("chain-of-thought", "What does GPT-3 175B score on GSM8K with chain of thought?").startswith("46.9: Table 1 (page 20), row GPT-3 175B (chain of thought)")


def test_another_version_or_family_member_is_not_matched(ask):
    for question in ("What does GPT-4 175B score on SingleOp?", "What does GPT-4 score on SingleOp?"):
        answer = ask("chain-of-thought", question)
        assert "90.9" not in answer and "88.8" not in answer
    answer = ask("mixtral", "What does LLaMA 2 score on MMLU?")
    assert "LLaMA 2 70B" in answer and "LLaMA 1 33B" not in answer


@pytest.mark.parametrize("claim, passages, expected", [
    ("GPT-3 175B scores 46.9 on GSM8K with chain-of-thought prompting.", [ROW, NAMED], "supported"),
    ("GPT-3 175B scores 15.6 on GSM8K with chain-of-thought prompting.", [ROW, NAMED], "contradicted"),
    ("GPT-3 175B scores 46.9 on GSM8K with chain-of-thought prompting.", [ROW], "insufficient_evidence"),  # nothing cited names GPT-3: the mapping is uncertain
    ("GPT-4 175B scores 46.9 on GSM8K with chain-of-thought prompting.", [ROW, NAMED], "insufficient_evidence"),
    ("GPT 175B scores 46.9 on GSM8K with chain-of-thought prompting.", [ROW], "supported"),
])
def test_the_claim_side_matches_the_same_row(claim, passages, expected):
    assert assess(claim, passages)[0]["verdict"] == expected
