"""Equation, reference-number, author and cited-by answers carry the paper evidence they were made from as structured citations (copied from the parsed paper, never composed); an unresolved equation or reference cites nothing."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.platform import platform
from backend.session import session_manager

pytestmark = pytest.mark.prereqai


@pytest.fixture
def dpo(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path))
    monkeypatch.delenv("PREREQAI_TUTOR_PROVIDER", raising=False)
    session_manager.sessions.clear()
    yield platform.analyze("backend/prereqai_eval/benchmark/pdfs/dpo.pdf")["session_id"]
    session_manager.sessions.clear()


def ask(session, question):
    return TestClient(app, base_url="http://localhost").post(f"/api/session/{session}/question", json={"question": question}).json()["responses"][0]


def test_an_equation_answer_cites_the_equation_and_its_introducing_sentence(dpo):
    answer = ask(dpo, "What is equation 4?")
    assert answer["grounding"] == "evidence"
    equation, *rest = answer["citations"]
    assert equation["passage_id"].startswith("equation~") and equation["page_number"] == 4 and equation["section"].startswith("4 Direct") and equation["equation"] == "4"
    assert rest and all(c["quote"] in answer["answer"] for c in answer["citations"])


def test_a_reference_answer_cites_that_bibliography_entry(dpo):
    answer = ask(dpo, "What is reference 40?")
    assert [c["passage_id"] for c in answer["citations"]] == ["reference~40"] and "Stiennon" in answer["citations"][0]["quote"] and answer["citations"][0]["section"] == "References"


def test_an_author_answer_cites_the_pdf_metadata(dpo):
    answer = ask(dpo, "Who are the authors of this paper?")
    assert [c["passage_id"] for c in answer["citations"]] == ["metadata~authors"] and "Rafailov" in answer["citations"][0]["quote"]


def test_a_cited_by_answer_cites_the_sentence_and_the_resolved_reference(dpo):
    ids = [c["passage_id"] for c in ask(dpo, "Which paper introduced PPO?")["citations"]]
    assert ids[0].startswith("p-") and any(i.startswith("reference~") for i in ids[1:])


def test_an_unresolved_equation_or_reference_cites_nothing(dpo):
    for question in ("What is equation 99?", "What is reference 999?"):
        answer = ask(dpo, question)
        assert answer["citations"] == [] and answer["grounding"] == ""
