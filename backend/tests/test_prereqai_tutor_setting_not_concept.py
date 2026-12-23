"""A question about a setting's value is never answered as an unknown concept (24 Dec 2026 audit task 13): "What is the window size?" and "What is the beam size?" got "'window size' is not
in PreReqAI's built-in concept registry", as if the learner had asked what a concept is; they now get the plain answer that the paper does not say."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.platform import platform
from backend.session import session_manager
from backend.tutor.rule_based_tutor import NO_EVIDENCE_ANSWER, RuleBasedTutor

pytestmark = pytest.mark.prereqai


@pytest.fixture
def ask(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path))
    monkeypatch.delenv("PREREQAI_TUTOR_PROVIDER", raising=False)
    session_manager.sessions.clear()
    made = {}

    def run(name, question):
        if name not in made:
            made[name] = platform.analyze(f"backend/prereqai_eval/benchmark/pdfs/{name}.pdf")["session_id"]
        return TestClient(app, base_url="http://localhost").post(f"/api/session/{made[name]}/question", json={"question": question}).json()["responses"][0]
    yield run
    session_manager.sessions.clear()


@pytest.mark.parametrize("name,question", [("dpo", "What is the window size?"), ("dpo", "What is the sliding window size?"), ("dpo", "What is the beam size?"), ("mixtral", "What is the batch size?")])
def test_an_unstated_setting_gets_the_no_evidence_answer(ask, name, question):
    answer = ask(name, question)["answer"]
    assert "concept registry" not in answer and answer == NO_EVIDENCE_ANSWER


@pytest.mark.parametrize("question", ["What is the window size?", "What is the number of layers?", "What is the dropout rate?", "What is the learning rate?", "What is the value of beta?"])
def test_setting_questions_are_not_unknown_concepts(question):
    assert RuleBasedTutor._unsupported_concept_answer(question) == ""


@pytest.mark.parametrize("question", ["What is a hypernetwork?", "Explain quokka networks"])
def test_a_genuinely_unknown_concept_keeps_the_registry_note(question):
    assert "not in PreReqAI's built-in concept registry" in RuleBasedTutor._unsupported_concept_answer(question)


def test_a_registered_concept_question_is_left_alone():
    assert RuleBasedTutor._unsupported_concept_answer("What is the attention mechanism?") == ""
