"""The equation list and the equation-number lookup agree (audit 26 Dec 2026): the list printed internal ids "(1) (2) (3)" for Mixtral, whose equations carry no number, and
"What does equation 2 say?" then answered "I did not extract an equation numbered 2". The list shows the paper's own number, else "unnumbered (Nth)", and the lookup says
the paper numbers none and gives the Nth one."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.tutor.rule_based_tutor import _ordinal

pytestmark = pytest.mark.prereqai
LIST = "Which equations are in the paper?"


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


def test_an_unnumbered_list_says_unnumbered_with_its_place(ask):
    answer = ask("mixtral", LIST)
    assert "(unnumbered (1st))" in answer and "(unnumbered (3rd)) y = " in answer and "(1) " not in answer


def test_the_lookup_explains_and_gives_the_equation_in_that_place(ask):
    answer = ask("mixtral", "What does equation 2 say?")
    assert answer.startswith("This paper does not number its equations") and "G(x) := Softmax(TopK(x · Wg))" in answer


def test_a_place_past_the_last_equation_says_the_paper_numbers_none(ask):
    answer = ask("mixtral", "What does equation 40 say?")
    assert "does not number its equations; I extracted 3" in answer


def test_a_numbered_paper_is_unchanged(ask):
    assert ask("dpo", "What does equation 7 say?").startswith("Equation 7 (page 4, section 4 Direct Preference Optimization): LDPO")
    assert "(Equation 1) p∗(y1" in ask("dpo", LIST)


@pytest.mark.parametrize("n, word", [(1, "1st"), (2, "2nd"), (3, "3rd"), (4, "4th"), (11, "11th"), (12, "12th"), (13, "13th"), (21, "21st"), (22, "22nd"), (111, "111th")])
def test_ordinals(n, word):
    assert _ordinal(n) == word
