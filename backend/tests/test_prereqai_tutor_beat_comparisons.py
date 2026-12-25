"""Comparisons worded with "beat", "outperform", "ahead of" and "by how many points" are answered as comparisons (audit 29 Dec 2026): "Does Mixtral beat LLaMA 2 70B on MMLU?" returned one
figure, and "How much does Mixtral beat LLaMA 2 70B by on GSM8K?" was refused because "beat" was read as a qualifier the tables lack."""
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

    def answer(question):
        response = client.post(f"/api/session/{session}/question", json={"question": question}).json()["responses"][0]
        return response["answer"], response.get("citations") or []
    yield answer
    patch.undo()


@pytest.mark.parametrize("question, verdict", [
    ("Does Mixtral beat LLaMA 2 70B on MMLU?", "Yes. "),
    ("Does LLaMA 2 70B beat Mixtral on MMLU?", "No. "),
    ("Does Mixtral outperform LLaMA 2 70B on MMLU?", "Yes. "),
    ("Does Mistral 7B outperform Mixtral on MMLU?", "No. "),
    ("Is Mixtral ahead of LLaMA 2 13B on GSM8K?", "Yes. "),
    ("Is Mixtral higher than Mistral 7B on MMLU?", "Yes. "),
    ("Is Mistral 7B lower than Mixtral on MMLU?", "Yes. "),
])
def test_a_yes_or_no_comparison_answers_in_the_direction_asked(ask, question, verdict):
    answer, citations = ask(question)
    assert answer.startswith(verdict + "Mixtral 8x7B, ")
    assert len(citations) == 2


@pytest.mark.parametrize("question, expected", [
    ("How much does Mixtral beat LLaMA 2 70B by on GSM8K?", "higher by 4.8 percentage points (+4.8)."),
    ("By how many points does Mixtral beat Mistral 7B on MMLU?", "higher by 8.1 percentage points (+8.1)."),
    ("How many points does Mixtral outperform LLaMA 2 70B by on MMLU?", "higher by 0.7 percentage points (+0.7)."),
])
def test_how_much_one_beats_another_by_is_calculated(ask, question, expected):
    answer, citations = ask(question)
    assert answer.endswith(expected) and "Mixtral 8x7B" in answer
    assert len(citations) == 2


def test_beat_is_not_a_qualifier_the_tables_lack(ask):
    assert "only without" not in ask("How much does Mixtral beat LLaMA 2 70B by on GSM8K?")[0]


def test_an_entity_the_tables_lack_is_not_compared(ask):
    answer, _ = ask("Does GPT-4 beat Mixtral on MMLU?")
    assert answer.startswith("Only Mixtral 8x7B has a MMLU figure") and not answer.startswith(("Yes", "No"))


def test_a_real_qualifier_is_still_enforced(ask):
    answer, _ = ask("Does Mixtral beat LLaMA 2 70B on French MMLU?")
    assert "Table 4" in answer and "French MMLU" in answer


def test_an_open_comparison_without_a_yes_or_no_has_no_verdict_word(ask):
    assert ask("Which scores higher on MMLU, Mixtral 8x7B or Mistral 7B?")[0].startswith("Mixtral 8x7B, MMLU")
