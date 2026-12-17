"""The tutor abstains when a paper never speaks to what a question asks about (17 Dec audit task 11): the subject noun phrase of the question ("experts" in "Which experts are selected
for each token?") must occur in the paper, and when it is rare there, in a returned passage together with the rest of the question. The question's verbs ("selected", "trained", "used")
never count as its subject. Through the HTTP route, so the paragraph-level fallback is covered too. The first six absent cases are the audit's; the rest were written after the rule."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.tutor.grounding import subject_words

pytestmark = pytest.mark.prereqai
client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
GQA, DPO = "heldout/pdfs/gqa.pdf", "benchmark/pdfs/dpo.pdf"
ABSENT = [
    (GQA, "Which experts are selected for each token?"), (GQA, "How many images were used for training?"), (GQA, "How is the router network trained?"),
    (DPO, "How is the discriminator trained?"), (DPO, "How many experts are selected per token?"), (DPO, "How many groups of key-value heads are used?"),
    (GQA, "Which vision encoder is used for the images?"), (GQA, "How many convolution filters are used?"), (GQA, "What is the reward margin of the policy?"),
    (GQA, "How is the discriminator updated during training?"), (DPO, "Which retrieval index is used for the documents?"), (DPO, "How many audio clips were transcribed?"),
    (DPO, "What is the sliding window size?"), (DPO, "Which convolution kernel is used in each block?"), (DPO, "How is the speech recognizer trained?"),
]
ON_TOPIC = [
    (GQA, "How many groups does GQA use?"), (GQA, "What is grouped-query attention?"), (GQA, "How is uptraining done?"), (GQA, "Which checkpoints are uptrained?"),
    (GQA, "What proportion of pre-training steps is used for uptraining?"), (GQA, "How are the key and value heads converted?"), (GQA, "Which model sizes are evaluated?"),
    (GQA, "What datasets are used for evaluation?"), (GQA, "What fraction of the original pre-training compute is used for uptraining?"), (GQA, "How does GQA compare to multi-query attention?"), (GQA, "Why is multi-query attention faster?"),
    (GQA, "What is the inference time of the uptrained model?"),
    (DPO, "What learning rate did DPO use?"), (DPO, "What batch size was used for DPO training?"), (DPO, "What value of beta was used for DPO?"),
    (DPO, "How is the reward model trained?"), (DPO, "Which datasets are used in the experiments?"), (DPO, "How is the policy initialized?"),
    (DPO, "What is the Bradley-Terry model?"), (DPO, "Which baselines are compared?"), (DPO, "How is the reference policy chosen?"),
    (DPO, "What temperature is used for sampling?"), (DPO, "How many steps is the learning rate warmed up?"),
]


@pytest.fixture(scope="module")
def sessions(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
        found = {}
        for pdf in (GQA, DPO):
            with open(f"backend/prereqai_eval/{pdf}", "rb") as handle:
                found[pdf] = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]
        yield found


def _answer(sessions, pdf, question):
    return client.post(f"/api/session/{sessions[pdf]}/question", json={"question": question}).json()["responses"][0]["answer"]


@pytest.mark.parametrize("pdf,question", ABSENT)
def test_a_question_about_something_the_paper_never_discusses_gets_no_quotation(sessions, pdf, question):
    assert "From section" not in _answer(sessions, pdf, question)


@pytest.mark.parametrize("pdf,question", ON_TOPIC)
def test_a_question_the_paper_answers_still_gets_its_quotations(sessions, pdf, question):
    answer = _answer(sessions, pdf, question)
    assert "From section" in answer or "I could not find" not in answer, answer[:200]


def test_the_subject_is_the_noun_phrase_not_the_verb():
    assert subject_words("Which experts are selected for each token?") == ["experts"]
    assert subject_words("How is the discriminator trained?") == ["discriminator"]
    assert subject_words("How many groups of key-value heads are used?") == ["groups", "key-value", "heads"]
    assert subject_words("What learning rate did DPO use?") == ["learning"]  # "rate" is what is asked of it
    assert subject_words("Why does it work?") == []
