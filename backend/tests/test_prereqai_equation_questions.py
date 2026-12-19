"""Equation questions are answered from the paper's numbered equations (19 Dec audit task 7): "equation 7", "Eq. (7)" and the other forms of a number serve that equation with its rendered expression, page,
section and introducing sentence; "What is the DPO loss / objective?" serves the equation whose left-hand side names the method (L_DPO, not its gradient); the garbled-extraction warning is kept; an absent number
is said so; "What is X?" definitions and the list of equations are unchanged."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.platform import platform

pytestmark = pytest.mark.prereqai
client = TestClient(app, base_url="http://localhost")


@pytest.fixture(scope="module")
def session(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
        yield platform.analyze("backend/prereqai_eval/benchmark/pdfs/dpo.pdf")["session_id"]


def ask(session, question):
    response = client.post(f"/api/session/{session}/question", json={"question": question})
    assert response.status_code == 200, response.text
    return response.json()["responses"][0]["answer"]


@pytest.mark.parametrize("question", ["What does equation 7 say?", "What is equation (7)?", "Show me Eq. 7", "Explain Eq. (7)", "eq 7", "What does Equation 7 mean?", "Show formula 7"])
def test_every_form_of_a_number_serves_that_equation(session, question):
    answer = ask(session, question)
    assert answer.startswith("Equation 7 (page 4, section 4 Direct Preference Optimization): LDPO(πθ; πref) =")
    assert "The paper introduces it: “" in answer and "Eq. 7" in answer and answer.count("\nEquation") == 0  # one equation, with the sentence that cites it


def test_equation_3_carries_the_papers_own_meaning_of_its_symbols(session):
    answer = ask(session, "Explain Eq. (3)")
    assert answer.startswith("Equation 3 (page 3, section 3 Preliminaries)") and "β: a parameter controlling the deviation from the base reference policy" in answer


@pytest.mark.parametrize("question", ["What is the DPO loss?", "What is the objective of DPO?", "What is the DPO loss function?"])
def test_a_named_methods_loss_is_the_equation_whose_left_hand_side_names_it(session, question):
    answer = ask(session, question)
    assert answer.startswith("Equation 7 (page 4") and "LDPO(πθ; πref)" in answer and "∇" not in answer.split("\n")[0]  # the loss, not its gradient in the appendix


def test_a_garbled_extraction_keeps_its_warning(session):
    answer = ask(session, "Show me Eq. 9")
    assert answer.startswith("Equation 9") and "Warning: the extraction of this equation looks garbled (brace or bracket residue)" in answer


def test_a_number_the_paper_does_not_have_says_so_and_lists_the_numbers(session):
    answer = ask(session, "What does equation 99 say?")
    assert answer.startswith("I did not extract an equation numbered 99") and "1, 2, 3" in answer


def test_definitions_and_the_equation_list_are_unchanged(session):
    assert ask(session, "Which equations are in the paper?").startswith("The paper has 60 extracted equations:")
    assert not ask(session, "What is attention?").startswith("Equation")
    assert not ask(session, "What is the loss function?").startswith("Equation")  # no method named: not an equation request
