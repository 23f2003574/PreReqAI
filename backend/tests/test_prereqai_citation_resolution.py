"""Citation markers and paper metadata are resolved from the paper itself (19 Dec audit task 8): "Which paper introduced PPO?" and "Who proposed the Bradley-Terry model?" name the bibliography entry cited
beside the name ([39], [5]) with its authors, title and year; "Who are the authors of this paper?" reads the PDF's metadata; a quotation that carries [n] is followed by what n is; a number the bibliography
does not hold is reported as unresolved, never given a reference."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend import reading_list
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


def test_which_paper_introduced_ppo_names_the_cited_reference(session):
    answer = ask(session, "Which paper introduced PPO?")
    assert "[39] J. Schulman, F. Wolski, P. Dhariwal et al., “Proximal policy optimization algorithms” (2017)" in answer and "PPO [39]" in answer


def test_who_proposed_the_bradley_terry_model_names_the_cited_reference(session):
    answer = ask(session, "Who proposed the Bradley-Terry model?")
    assert "[5] R. A. Bradley, M. E. Terry, “Rank analysis of incomplete block designs: I. the method of paired comparisons” (1952)" in answer


def test_the_authors_come_from_the_pdf_metadata(session):
    answer = ask(session, "Who are the authors of this paper?")
    assert answer.startswith("“Direct Preference Optimization: Your Language Model is Secretly a Reward Model” is by Rafael Rafailov, Archit Sharma") and "metadata" in answer


def test_a_reference_asked_by_number_and_one_the_paper_lacks(session):
    assert "Neural text generation with unlikelihood training” (2019)" in ask(session, "What is reference 46?")
    assert ask(session, "What is reference 999?") == "This paper's parsed bibliography has no reference [999]."
    assert "reference policy" in ask(session, "What is the reference policy?").lower()  # not a reference number


def test_a_quotation_with_a_marker_is_followed_by_what_the_marker_is(session):
    answer = ask(session, "What preference model does DPO rely on?")
    assert "Citations in these quotations:" in answer and "[5] R. A. Bradley" in answer


def test_a_subject_the_paper_cites_nothing_for_is_not_given_a_reference(session):
    assert "cites [" not in ask(session, "Who proposed the transformer?")


def test_unresolved_markers_are_reported_not_invented():
    paper = SimpleNamespace(references=[SimpleNamespace(reference_number=5, raw_text="A. Author. Some title. 2001.")],
                            related_papers=[SimpleNamespace(reference_number=5, title="Some title", authors=["A. Author"], year=2001)])
    assert reading_list.resolve_markers(paper, ["It works [5], as shown [99]."]) == "[5] A. Author, “Some title” (2001); [99] is not in this paper's parsed bibliography, so I cannot say what it refers to"
    assert reading_list.resolve_markers(paper, ["No citation here."]) == ""
    assert reading_list.describe_reference(paper, 7) is None
    many = SimpleNamespace(references=[SimpleNamespace(reference_number=1, raw_text="raw text as written")], related_papers=[])
    assert reading_list.describe_reference(many, 1) == "raw text as written"  # no title parsed: the reference as written
