""""How much does chain of thought improve PaLM 540B on GSM8K?" is answered with the change between the two figures of the paper's table (audit 28 Dec 2026): "improve" was read
as a qualifier the tables lack, and the tutor refused. Both figures and the table are cited; a figure the paper gives under one condition only shows no change."""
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


def test_the_change_a_condition_makes(ask):
    response = ask("chain-of-thought", "How much does chain of thought improve PaLM 540B on GSM8K?")
    assert response["answer"] == "Chain of thought raises PaLM 540B's GSM8K from 17.9 (standard) to 56.9 (CoT): +39.0 (Table 2, page 21)."
    assert response["citations"] and all("PaLM 540B" in c.get("text", c.get("quote", str(c))) for c in response["citations"])
    assert ask("chain-of-thought", "How much does CoT improve PaLM 540B on GSM8K?")["answer"].endswith("+39.0 (Table 2, page 21).")


def test_a_change_for_the_worse_and_one_from_condition_rows(ask):
    assert ask("chain-of-thought", "How much does chain of thought improve LaMDA 137B on AQuA?")["answer"].startswith("Chain of thought lowers LaMDA 137B's AQuA from 25.5 (standard) to 20.6 (CoT): -4.9")
    assert ask("chain-of-thought", "How much does an external calculator improve LaMDA 137B on GSM8K?")["answer"].startswith(
        "An external calculator raises LaMDA 137B's GSM8K from 6.5 (standard) to 17.8 (+ ext. calc): +11.3 (Table 1")


def test_a_single_condition_shows_no_change(ask):
    answer = ask("mixtral", "How much does chain of thought improve Mixtral 8x7B on MMLU?")["answer"]
    assert "under one condition only" in answer and "70.6" not in answer


def test_other_questions_are_not_read_as_changes(ask):
    assert ask("chain-of-thought", "What does PaLM 540B score on GSM8K?")["answer"].startswith("17.9 (standard) and 56.9 (CoT): Table 2")
    assert ask("chain-of-thought", "How much does PaLM 540B score on GSM8K?")["answer"].startswith("17.9 (standard) and 56.9 (CoT): Table 2")
    assert "PaLM 540B is higher" in ask("chain-of-thought", "Which scores higher on GSM8K, PaLM 540B or LaMDA 137B?")["answer"]
