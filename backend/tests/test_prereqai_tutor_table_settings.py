"""An evaluation setting the paper states for a benchmark is the setting of its table's figure (audit 28 Dec 2026): "What does Mixtral 8x7B score on MMLU 5-shot?" was refused
("only without “shot”") although the paper lists "MMLU [16] (5-shot)". A setting the paper does not use for the benchmark is still refused, and so is a language no table has."""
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


def test_the_stated_setting_gets_the_tables_figure(ask):
    assert ask("What does Mixtral 8x7B score on MMLU 5-shot?").startswith("70.6%: Table 2 (page 4), row Mixtral 8x7B, column MMLU (the paper evaluates MMLU 5-shot)")
    assert ask("What does Mixtral 8x7B score on GSM8K 8-shot?").startswith("74.4%: Table 2")
    assert ask("What does Mixtral 8x7B score on HellaSwag 10-shot?").startswith("86.7%: Table 3")


def test_another_setting_or_language_is_refused(ask):
    assert ask("What does Mixtral 8x7B score on MMLU 0-shot?") == "The paper evaluates MMLU 5-shot, not 0-shot, so its table has no figure for the setting you asked about."
    answer = ask("What does Mixtral 8x7B score on HellaSwag 0-shot?")
    assert "10-shot, not 0-shot" in answer and "86.7" not in answer
    assert "japanese" in ask("What does Mixtral 8x7B score on Japanese MMLU?")


def test_a_question_without_a_setting_is_unchanged(ask):
    answer = ask("What does Mixtral 8x7B score on MMLU?")
    assert answer.startswith("70.6%: Table 2 (page 4), row Mixtral 8x7B, column MMLU. The row reads")
