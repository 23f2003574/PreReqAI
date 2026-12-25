"""Models are ranked on a benchmark a table abbreviates in its headers (audit 29 Dec 2026): "Which model is worst on HellaSwag?", "...lowest on WinoGrande?", "...best on ARC Challenge?"
and "...best on NaturalQuestions?" fell back to quotations because Mixtral's Table 2 heads the columns HellaS, WinoG, Arc-c and NQ."""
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

    def answer(question, paper="mixtral"):
        response = client.post(f"/api/session/{sessions[paper]}/question", json={"question": question}).json()["responses"][0]
        return response["answer"], response.get("citations") or []
    yield answer
    patch.undo()


@pytest.mark.parametrize("question, expected", [
    ("Which model is worst on HellaSwag?", "LLaMA 2 7B is lowest on HellaS in Table 2 (page 4), at 77.1%, among the 6 models it lists."),
    ("Which model is best on HellaSwag?", "LLaMA 2 70B is highest on HellaS in Table 2 (page 4), at 85.4%, among the 6 models it lists."),
    ("Which model scores lowest on WinoGrande?", "LLaMA 2 7B is lowest on WinoG in Table 2 (page 4), at 69.5%, among the 6 models it lists."),
    ("Which model is best on ARC Challenge?", "Mixtral 8x7B is highest on Arc-c in Table 2 (page 4), at 59.7%, among the 6 models it lists."),
    ("Which model is best on ARC Easy?", "Mixtral 8x7B is highest on Arc-e in Table 2 (page 4), at 83.1%, among the 6 models it lists."),
    ("Which model is best on NaturalQuestions?", "Mixtral 8x7B is highest on NQ in Table 2 (page 4), at 30.6%, among the 6 models it lists."),
    ("Which model is best on TriviaQA?", "LLaMA 2 70B is highest on TriQA in Table 2 (page 4), at 73.0%, among the 6 models it lists."),
    ("Which model is best on HumanEval?", "Mixtral 8x7B is highest on HumanE in Table 2 (page 4), at 40.2%, among the 6 models it lists."),
])
def test_the_ranking_names_the_model_figure_table_and_count(ask, question, expected):
    answer, citations = ask(question)
    assert answer == expected
    assert len(citations) == 1


def test_arc_easy_and_arc_challenge_are_ranked_separately(ask):
    assert "Arc-e" in ask("Which model is best on ARC Easy?")[0] and "Arc-c" not in ask("Which model is best on ARC Easy?")[0]
    assert "Arc-c" in ask("Which model is worst on ARC Challenge?")[0]


def test_a_full_word_header_and_the_other_paper_are_unchanged(ask):
    assert ask("Which model is best on MMLU?")[0].startswith("Mixtral 8x7B is highest on MMLU in Table 2 (page 4), at 70.6%")
    assert ask("Which model is best on GSM8K?", "chain-of-thought")[0].startswith("Codex is highest on GSM8K with CoT in Table 2 (page 21), at 63.1")


@pytest.mark.parametrize("question", ["Which model is best on MATH-500?", "Which model is best on CommonsenseQA?", "Which model is best on ARC?"])
def test_a_benchmark_the_tables_lack_is_not_ranked(ask, question):
    answer, _ = ask(question)
    assert " is highest on " not in answer and " is lowest on " not in answer
