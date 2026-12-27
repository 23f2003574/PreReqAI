"""What a notebook is about (reported 26 Dec 2026): "What is this notebook about?" quoted a setup line ("To ensure this notebook continues to produce the same outputs...") from page 16.
A document with no abstract is described by how it opens, its title and first text; a paper with an abstract is still described by the abstract."""
import pytest
from fastapi.testclient import TestClient

pytest.importorskip("reportlab")

from reportlab.pdfgen import canvas as rl  # noqa: E402

from backend.main import app  # noqa: E402

pytestmark = pytest.mark.prereqai
LINES = ["Open In Colab", "Chapter 7 - Ensemble Learning and Random Forests", "This notebook contains all the sample code and solutions to the exercises in chapter 7.", "",
         "Setup", "This project requires Python 3.7 or above and the scikit-learn library, which is installed in the first cell.", "To ensure this notebook continues to produce the same outputs, it sets a flag explicitly to True."]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "sessions"))
    monkeypatch.delenv("PREREQAI_PROFILE_DIR", raising=False)
    return TestClient(app, base_url="http://localhost")


def _ask(client, path, question):
    with open(path, "rb") as handle:
        session = client.post("/api/prerequisites/analyze", files={"paper": ("n.pdf", handle, "application/pdf")}).json()["session_id"]
    return client.post(f"/api/session/{session}/question", json={"question": question}).json()["responses"][0]


def test_a_notebook_is_described_by_how_it_opens(client, tmp_path):
    path = tmp_path / "nb.pdf"
    c = rl.Canvas(str(path), pagesize=(612, 792), invariant=1)
    c.setFont("Helvetica", 10)
    for number, line in enumerate(LINES):
        c.drawString(60, 740 - number * 14, line)
    c.save()
    for question in ("What is this notebook about?", "What is this document about?"):
        response = _ask(client, path, question)
        assert "this is how it opens" in response["answer"] and "all the sample code and solutions to the exercises in chapter 7" in response["answer"]
        assert "continues to produce the same outputs" not in response["answer"] and response["citations"]


def test_a_paper_with_an_abstract_is_still_described_by_its_abstract(client):
    response = _ask(client, "backend/prereqai_eval/benchmark/pdfs/mixtral.pdf", "What is this document about?")
    assert 'From section "Abstract"' in response["answer"] and "this is how it opens" not in response["answer"]
