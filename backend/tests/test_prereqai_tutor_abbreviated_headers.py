"""A benchmark a table abbreviates in its headers is found by its full name (audit 29 Dec 2026): Mixtral's Table 2 heads its columns HellaS, WinoG, Arc-e, Arc-c, NQ, TriQA and HumanE.
"ARC Easy" was answered with the ARC Challenge row of Table 3 (85.8%, a different benchmark, with a citation) because the benchmark "ARC" was taken for a family name like "Mixtral",
and HumanEval, TriviaQA and NaturalQuestions got quotations instead of the figures of Table 2."""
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


@pytest.mark.parametrize("question, start", [
    ("What does LLaMA 2 70B score on ARC Easy?", "79.9%: Table 2 (page 4), row LLaMA 2 70B, column Arc-e"),
    ("What does Mixtral 8x7B score on ARC Easy?", "83.1%: Table 2 (page 4), row Mixtral 8x7B, column Arc-e"),
    ("What does LLaMA 2 70B score on HumanEval?", "29.3%: Table 2 (page 4), row LLaMA 2 70B, column HumanE"),
    ("What does LLaMA 2 70B score on TriviaQA?", "73.0%: Table 2 (page 4), row LLaMA 2 70B, column TriQA"),
    ("What does LLaMA 2 70B score on NaturalQuestions?", "25.4%: Table 2 (page 4), row LLaMA 2 70B, column NQ"),
    ("What does LLaMA 2 7B score on HellaSwag?", "77.1%: Table 2 (page 4), row LLaMA 2 7B, column HellaS"),
    ("What does Mixtral score on Arc Challenge?", "59.7%: Table 2 (page 4), row Mixtral 8x7B, column Arc-c"),
])
def test_a_spelled_out_benchmark_is_the_column_its_header_abbreviates(ask, question, start):
    assert ask(question).startswith(start)


def test_arc_easy_is_never_the_arc_challenge_row(ask):
    answer = ask("What does LLaMA 2 70B score on ARC Easy?").split("The row reads")[0]  # the figure and its address, not the whole row quoted after them
    assert "ARC Challenge" not in answer and "Arc-c" not in answer and "85.1" not in answer


def test_the_abbreviation_itself_and_other_benchmarks_still_work(ask):
    assert ask("What does Mixtral 8x7B score on Arc-e?").startswith("83.1%: Table 2")
    assert ask("What does Mixtral 8x7B score on Math?").startswith("28.4%: Table 2")
    assert ask("What does Mixtral 8x7B score on ARC Challenge?").startswith("85.8%: Table 3")


@pytest.mark.parametrize("question", [
    "What does Mixtral 8x7B score on MATH-500?",
    "What does Mixtral 8x7B score on CommonsenseQA?",
    "What does Mixtral 8x7B score on ARC Hard?",
])
def test_a_benchmark_the_tables_lack_is_not_answered_with_a_similar_one(ask, question):
    answer = ask(question)
    assert not answer[:1].isdigit() and "column" not in answer.split(".")[0]


def test_a_qualifier_the_tables_lack_is_still_refused(ask):
    assert "only without" in ask("What does Mixtral 8x7B Instruct score on HellaSwag?")
