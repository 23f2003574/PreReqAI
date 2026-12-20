"""An answer made of quotations carries them as structured citations: the stored passage, its page and its section, copied and never composed; an answer that quotes nothing cites nothing."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.tests.test_prereqai_extractive_tutor import _ask
from backend.tutor.rule_based_tutor import RuleBasedTutor

pytestmark = pytest.mark.prereqai


def test_paragraph_quotations_are_cited_with_their_text_and_section():
    response = _ask("How does the paper handle positional information?")
    assert response.grounding == "extractive" and response.citations
    cited = response.citations[0]
    assert cited["section"] == "3 Model Architecture" and cited["quote"] in response.answer and cited["passage_id"] == "2"
    assert set(cited) == {"passage_id", "quote", "sentence", "page_number", "section"}


def test_a_declined_question_cites_nothing():
    response = _ask("What does the paper say about quantum gravity?")
    assert response.citations == [] and response.grounding == ""


def test_a_passage_without_text_or_identifier_is_not_cited():
    assert RuleBasedTutor._citations([{"text": "", "paragraph_id": 1}, {"text": "Some words.", "paragraph_id": None}, {"sentence": "Kept sentence.", "passage_id": "p-1", "page_number": 4, "section": ""}]) == [
        {"passage_id": "p-1", "quote": "Kept sentence.", "sentence": "Kept sentence.", "page_number": 4, "section": ""}]


@pytest.fixture
def dpo_session(tmp_path, monkeypatch):
    from backend.platform import platform
    from backend.session import session_manager

    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path))
    monkeypatch.delenv("PREREQAI_TUTOR_PROVIDER", raising=False)
    session_manager.sessions.clear()
    yield platform.analyze("backend/prereqai_eval/benchmark/pdfs/dpo.pdf")["session_id"]
    session_manager.sessions.clear()


def test_the_session_question_api_returns_the_citations(dpo_session):
    client = TestClient(app, base_url="http://localhost")
    answer = client.post(f"/api/session/{dpo_session}/question", json={"question": "What learning rate does DPO use?"}).json()["responses"][0]
    assert answer["grounding"] == "extractive" and answer["citations"]
    first = answer["citations"][0]
    assert first["page_number"] == 20 and first["section"].startswith("B DPO") and first["quote"] in answer["answer"]
    nothing = client.post(f"/api/session/{dpo_session}/question", json={"question": "What is the capital of France?"}).json()["responses"][0]
    assert nothing["citations"] == [] and nothing["grounding"] == ""
