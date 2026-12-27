"""How a paper reports its subject is not a word every answering sentence must repeat (audit 24 Dec 2026): "Which languages are evaluated?" on the Mixtral paper returned no passage,
although the paper says "Mixtral ... on 4 languages: French, German, Spanish, and Italian", because no sentence about languages also says "evaluated". Questions about a subject the
paper lacks, and off-topic questions, still get no passage."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.session import session_manager
from backend.tutor import grounding

pytestmark = pytest.mark.prereqai
PDFS = "backend/prereqai_eval/benchmark/pdfs/{}.pdf"


@pytest.fixture(scope="module")
def papers(tmp_path_factory):
    patch = pytest.MonkeyPatch()
    patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
    patch.delenv("PREREQAI_PROFILE_DIR", raising=False)
    client = TestClient(app, base_url="http://localhost")
    found = {}
    for name in ("mixtral", "dpo"):
        with open(PDFS.format(name), "rb") as handle:
            session = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]
        found[name] = session_manager.get(session).paper
    yield found
    patch.undo()


@pytest.mark.parametrize("question", ["Which languages are evaluated?", "Which languages are compared?", "Which languages is Mixtral evaluated on?", "Which languages does Mixtral support?"])
def test_the_languages_sentence_answers_however_the_question_reports_them(papers, question):
    passages = grounding.verified_passages(papers["mixtral"], question)
    assert any(all(language in p["sentence"] for language in ("French", "German", "Spanish", "Italian")) for p in passages)


def test_a_subject_the_paper_lacks_still_gets_no_passage(papers):
    why = []
    assert grounding.verified_passages(papers["dpo"], "Which experts are evaluated?", why=why) == [] and "subject" in why


@pytest.mark.parametrize("question", ["What is the capital of France?", "Who is the president of Brazil?"])
def test_off_topic_questions_still_get_no_passage(papers, question):
    assert grounding.verified_passages(papers["mixtral"], question) == []
