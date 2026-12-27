"""Ordinal equation and author questions (audit 27 Dec 2026): "What is the second equation?" listed every equation, "Who is the 26th author?" was refused although the metadata
lists 26 authors, and the single-equation answer said "Equation (unnumbered, id 2)" where the list says "unnumbered (2nd)"."""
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
    for name in ("mixtral", "dpo"):
        with open(f"backend/prereqai_eval/benchmark/pdfs/{name}.pdf", "rb") as handle:
            sessions[name] = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]
    yield lambda paper, question: client.post(f"/api/session/{sessions[paper]}/question", json={"question": question}).json()["responses"][0]["answer"]
    patch.undo()


def test_the_second_equation_of_an_unnumbered_paper_is_only_that_one(ask):
    answer = ask("mixtral", "What is the second equation?")
    assert answer.startswith("Equation (unnumbered (2nd))") and "G(x) := Softmax(TopK(x · Wg))" in answer and "The paper has 3 extracted" not in answer


def test_the_last_and_the_missing_ordinal(ask):
    assert ask("mixtral", "What is the last equation?").startswith("Equation (unnumbered (3rd))")
    assert ask("mixtral", "What is the 5th equation?") == "I extracted only 3 equations from this paper, so there is no 5th one."


def test_a_numbered_paper_gives_its_equation_2(ask):
    assert ask("dpo", "What is the second equation?").startswith("Equation 2 (page")


def test_the_lookup_by_number_uses_the_same_label(ask):
    assert "Equation (unnumbered (2nd))" in ask("mixtral", "What does equation 2 say?")


def test_digit_ordinal_authors(ask):
    assert ask("mixtral", "Who is the 26th author?") == "The 26th author (as listed in the PDF's metadata, 26 of 26) is William El Sayed."
    assert "only 26 authors, so there is no 27th author" in ask("mixtral", "Who is the 27th author?")


@pytest.mark.parametrize("question", ["Who is the first expert chosen?", "Which is the first expert?"])
def test_the_first_expert_is_neither(ask, question):
    answer = ask("mixtral", question)
    assert "author" not in answer.lower() and not answer.startswith("Equation")


def test_how_many_equations_is_unchanged(ask):
    assert ask("mixtral", "How many equations are there?").startswith("The paper has 3 extracted equations: (unnumbered (1st))")
