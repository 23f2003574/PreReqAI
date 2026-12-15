"""A question about something the paper does not discuss gets an abstention, not a quotation that shares one word with it ("capital of France" -> a sentence about the Axis powers controlling France).
On-topic questions still quote the paper. Development questions written by an AI assistant (15 Dec 2026 audit probe): not validation data."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.platform import platform

pytestmark = pytest.mark.prereqai

PDF = "backend/prereqai_eval/benchmark/pdfs/dpo.pdf"
OFF_TOPIC = ["What is the capital of France?", "Who is the president of Brazil?", "Who won the football world cup in 2022?", "How do I bake sourdough bread?",
             "What is the population of Tokyo?", "Explain the French revolution.", "What is photosynthesis?"]
ON_TOPIC = ["What does DPO optimise?", "How is the reward model used in RLHF?"]


@pytest.fixture(scope="module")
def ask():
    session_id = platform.analyze(PDF)["session_id"]
    client = TestClient(app, base_url="http://localhost")

    def _ask(question):
        return client.post(f"/api/session/{session_id}/question", json={"question": question}).json()["responses"][-1]["answer"]
    return _ask


@pytest.mark.parametrize("question", OFF_TOPIC)
def test_an_off_topic_question_is_not_answered_with_a_quotation(ask, question):
    answer = ask(question)
    assert "paper itself says" not in answer and "From section" not in answer


@pytest.mark.parametrize("question", ON_TOPIC)
def test_an_on_topic_question_still_quotes_the_paper(ask, question):
    answer = ask(question)
    assert "preference" in answer.lower() or "reward" in answer.lower()
