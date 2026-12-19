"""Time, difficulty, order and readiness questions reach the study plan only when they are about studying (19 Dec audit task 1): a question whose subject is something in the paper (its
context window, its training, its responses, GSM8K problems, the model) goes to paper retrieval and is answered from the paper or abstains, while "How long will it take me?", "How hard is
this paper?", "Am I ready?" and "What should I learn first?" keep their study-plan answers."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.platform import platform
from backend.tutor.rule_based_tutor import _asks_about_paper_content

pytestmark = pytest.mark.prereqai
client = TestClient(app, base_url="http://localhost")
PDFS = {name: f"backend/prereqai_eval/benchmark/pdfs/{name}.pdf" for name in ("mixtral", "chain-of-thought", "dpo")}
PLAN_OPENINGS = ("Plan about", "Difficulty:", "You are not ready", "You are ready", "Study these in order", "There are no prerequisites", "You have studied every")
PAPER_QUESTIONS = [
    ("mixtral", "How long is the context window?"),
    ("mixtral", "How many hours did training take?"),
    ("dpo", "How long did training take?"),
    ("dpo", "How long are the responses?"),
    ("chain-of-thought", "How difficult are the GSM8K problems?"),
    ("chain-of-thought", "How hard is the StrategyQA benchmark?"),
    ("mixtral", "Is the model ready to be deployed?"),
    ("dpo", "What should the model learn first?"),
    ("mixtral", "How much time does expert routing take at inference?"),
]
STUDY_QUESTIONS = [("How long will it take me to read this paper?", "Plan about"), ("How long will it take?", "Plan about"), ("How hard is this paper?", "Difficulty:"),
                   ("How difficult is it?", "Difficulty:"), ("Am I ready?", "You are"), ("What should I learn first?", "Study these in order"),
                   ("What should I study before reading the paper?", "Study these in order"), ("How many hours do I need to prepare?", "Plan about")]


@pytest.fixture(scope="module")
def sessions(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
        yield {name: platform.analyze(path)["session_id"] for name, path in PDFS.items()}


def ask(sessions, paper, question):
    response = client.post(f"/api/session/{sessions[paper]}/question", json={"question": question})
    assert response.status_code == 200, response.text
    return response.json()["responses"][0]


@pytest.mark.parametrize("paper, question", PAPER_QUESTIONS)
def test_a_question_about_the_papers_content_is_answered_from_the_paper_or_abstains(sessions, paper, question):
    answer = ask(sessions, paper, question)
    assert not answer["answer"].startswith(PLAN_OPENINGS), answer["answer"]
    assert answer["citations"] or "not" in answer["answer"].lower() or "could" in answer["answer"].lower()  # quotes the paper or says it cannot answer


@pytest.mark.parametrize("question, opening", STUDY_QUESTIONS)
def test_a_study_question_keeps_its_study_plan_answer(sessions, question, opening):
    assert ask(sessions, "mixtral", question)["answer"].startswith(opening)


class _Paper:
    learning_plan: list = []
    concepts: list = []


@pytest.mark.parametrize("text, expected", [
    ("how long is the context window?", True), ("how long did training take?", True), ("is the model ready to be deployed?", True),
    ("how long will it take me?", False), ("how hard is this paper?", False), ("am i ready?", False), ("how long will it take to finish the prerequisites?", False),
    ("what should we learn first?", False),
])
def test_the_subject_rule_on_its_own(text, expected):
    assert _asks_about_paper_content(text, _Paper()) is expected
