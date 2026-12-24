"""A passive asking verb does not steer retrieval (audit 26 Dec 2026, a Dec 24 carry-over): "Which languages are tested?" got no passage, because "test" pulled the search towards
test-set sentences and, with "languages" in a single sentence, the two-word question read as a coincidence. The verb is left out of the search; "Which test sets are used?" keeps
its noun and off-topic questions are still refused."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.session import session_manager
from backend.tutor import grounding

pytestmark = pytest.mark.prereqai
LANGUAGES = "French, German, Spanish, and Italian"


@pytest.fixture(scope="module")
def paper(tmp_path_factory):
    patch = pytest.MonkeyPatch()
    patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
    patch.delenv("PREREQAI_PROFILE_DIR", raising=False)
    client = TestClient(app, base_url="http://localhost")
    with open("backend/prereqai_eval/benchmark/pdfs/mixtral.pdf", "rb") as handle:
        session = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]
    yield session_manager.get(session).paper
    patch.undo()


def _sentences(paper, question):
    return [" ".join(passage["sentence"].split()) for passage in grounding.verified_passages(paper, question)]


@pytest.mark.parametrize("verb", ["tested", "measured", "reported", "evaluated", "compared"])
def test_the_languages_sentence_is_found_whatever_the_asking_verb(paper, verb):
    assert any(LANGUAGES in sentence for sentence in _sentences(paper, f"Which languages are {verb}?"))


@pytest.mark.parametrize("question, kept", [("Which languages are tested?", "Which languages are?"), ("Which test sets are used?", "Which test sets are used?"),
                                            ("We tested it.", "We tested it."), ("Is it tested?", "Is it tested?"), ("What was measured?", "What was?")])
def test_only_a_passive_asking_verb_is_left_out(question, kept):
    assert grounding._without_asking_verb(question) == kept


@pytest.mark.parametrize("question", ["Who won the football world cup?", "What is the capital of France?", "Which football teams are tested?"])
def test_off_topic_questions_are_still_refused(paper, question):
    assert _sentences(paper, question) == []
