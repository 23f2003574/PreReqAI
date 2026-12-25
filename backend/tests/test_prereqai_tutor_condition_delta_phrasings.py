"""The change a condition makes is answered in the other ways it is asked (audit 29 Dec 2026): "How much does an external calculator add to PaLM 540B on GSM8K?" returned the calculator's
58.6 alone, without the figure it adds to; "add", "gain" and an explicit baseline ("over standard prompting", "to chain of thought") were not delta questions."""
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
    with open("backend/prereqai_eval/benchmark/pdfs/chain-of-thought.pdf", "rb") as handle:
        session = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]

    def answer(question):
        response = client.post(f"/api/session/{session}/question", json={"question": question}).json()["responses"][0]
        return response["answer"], response.get("citations") or []
    yield answer
    patch.undo()


@pytest.mark.parametrize("question, expected, cites", [
    ("How much does an external calculator add to PaLM 540B on GSM8K?",
     "An external calculator raises PaLM 540B's GSM8K from 56.9 (CoT) to 58.6 (+ ext. calc): +1.7 (Table 1, page 20).", 2),
    ("How much does an external calculator add to chain of thought for PaLM 540B on GSM8K?",
     "An external calculator raises PaLM 540B's GSM8K from 56.9 (CoT) to 58.6 (+ ext. calc): +1.7 (Table 1, page 20).", 2),
    ("How much does an external calculator add over standard prompting for PaLM 540B on GSM8K?",
     "An external calculator raises PaLM 540B's GSM8K from 17.9 (standard) to 58.6 (+ ext. calc): +40.7 (Table 1, page 20).", 2),
    ("What does an external calculator add to Codex on GSM8K?",
     "An external calculator raises Codex's GSM8K from 63.1 (CoT) to 65.4 (+ ext. calc): +2.3 (Table 1, page 20).", 2),
    ("How many points does chain of thought add to GPT-3 175B on GSM8K?",
     "Chain of thought raises GPT 175B's GSM8K from 15.6 (standard) to 46.9 (CoT): +31.3 (Table 2, page 21).", 1),
    ("How much does chain of thought add to Codex on MAWPS?",
     "Chain of thought raises Codex's MAWPS from 78.7 (standard) to 92.6 (CoT): +13.9 (Table 2, page 21).", 1),
])
def test_an_addition_is_the_change_from_its_baseline_with_both_cells_cited(ask, question, expected, cites):
    answer, citations = ask(question)
    assert answer == expected
    assert len(citations) == cites


@pytest.mark.parametrize("question, expected", [
    ("By how many points does CoT beat standard prompting for PaLM 540B on SVAMP?", "CoT 79.0 versus standard 69.4 for PaLM 540B's SVAMP (Table 2, page 21): CoT is higher by 9.6 (+9.6)."),
    ("What is the difference between standard prompting and chain of thought for PaLM 62B on GSM8K?", "standard 9.6 versus CoT 29.9 for PaLM 62B's GSM8K (Table 2, page 21): CoT is higher by 20.3 (+20.3)."),
])
def test_differences_and_beats_between_conditions_give_the_paired_values_and_the_gap(ask, question, expected):
    assert ask(question)[0] == expected


def test_a_negative_change_keeps_its_sign(ask):
    assert ask("How much does CoT improve LaMDA 420M on GSM8K?")[0] == "Chain of thought lowers LaMDA 420M's GSM8K from 2.6 (standard) to 0.4 (CoT): -2.2 (Table 2, page 21)."


@pytest.mark.parametrize("question", [
    "How much does adding more data add to PaLM 540B on GSM8K?",
    "What does the paper add to the literature?",
])
def test_an_unrelated_use_of_add_is_not_a_delta_question(ask, question):
    answer, _ = ask(question)
    assert " from " not in answer.split(":")[0] or "raises" not in answer
    assert "raises" not in answer and "lowers" not in answer


def test_a_condition_the_model_lacks_is_not_invented(ask):
    answer, _ = ask("How much does an external calculator add to LaMDA 420M on GSM8K?")
    assert "raises" not in answer and "+" not in answer.split(".")[0]
