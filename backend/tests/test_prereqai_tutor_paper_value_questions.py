"""Questions that ask for a value a paper reports are answered from the paper, not with the concept's definition (18 Dec audit task 1): "What is the learning rate used for DPO?" returned the DPO
definition with no citation for five of six audited questions. A request for what a concept is still gets the definition."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.tutor.grounding import asks_for_paper_value

DPO = "backend/prereqai_eval/benchmark/pdfs/dpo.pdf"
VALUES = [("What is the beta used in DPO experiments?", "β = 0.1"), ("What is the learning rate used for DPO?", "1e-6"), ("What is the batch size used in DPO?", "batch size of 64"),
          ("What is the optimizer used in DPO?", "RMSprop"), ("What is the sampling temperature used for DPO summarization?", "temperature"), ("What is the KL coefficient used by DPO?", "β")]


@pytest.fixture(scope="module")
def dpo(tmp_path_factory):
    patch = pytest.MonkeyPatch()
    patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
    client = TestClient(app, base_url="http://localhost")
    sid = client.post("/api/prerequisites/analyze", files={"paper": ("dpo.pdf", open(DPO, "rb"), "application/pdf")}).json()["session_id"]
    patch.undo()  # the session is built; later test files must not inherit the folder
    return client, sid


def ask(dpo, question):
    client, sid = dpo
    return client.post(f"/api/session/{sid}/question", json={"question": question}).json()["responses"][0]["answer"]


@pytest.mark.parametrize("question, value", VALUES)
def test_a_value_question_quotes_the_paper_sentence_that_states_it(dpo, question, value):
    answer = ask(dpo, question)
    assert answer.startswith("I could not answer this with a prepared explanation") and "\u201c" in answer  # the paper's own words, framed as quotations
    assert value in answer
    assert not answer.startswith("Direct Preference Optimization:")


def test_what_a_concept_is_still_gets_the_definition(dpo):
    assert ask(dpo, "What is DPO?").startswith("Direct Preference Optimization:")
    assert ask(dpo, "What is the Bradley-Terry model?").startswith("Bradley-Terry Model:")


def test_a_purpose_question_and_an_unrelated_value_are_not_hijacked(dpo):
    assert not asks_for_paper_value("What is attention used for?") and not asks_for_paper_value("What is attention?")
    assert asks_for_paper_value("What is the learning rate used in DPO?") and asks_for_paper_value("What value of beta is used?")


def test_a_value_the_paper_never_reports_is_not_invented(dpo):
    answer = ask(dpo, "What is the image resolution used in DPO?")
    assert "\u201c" not in answer or "resolution" in answer.lower()
