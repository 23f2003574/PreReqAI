"""A multi-word question about something else ("Who won the football world cup in the final phase?") shares a word or two with the paper ("final", "phase",
"policy", "train") but is not about it: no passage is quoted. On-topic questions with an unknown abbreviation (KL, TL;DR) are still answered.
Questions written by an AI assistant (16 Dec 2026 audit and sprint): development cases, not validation data."""

import pytest

from backend.platform import platform
from backend.prereqai_eval import retrieval_real
from backend.session import session_manager
from backend.tutor.grounding import verified_passages

pytestmark = pytest.mark.prereqai

OFF_TOPIC = ["Who won the football world cup in the final phase?", "What is the best policy for my car insurance?", "What time does the train to London leave?",
             "Which stock should I buy for long term returns?", "Which team won the cricket match last season?", "How should I train my dog to sit?",
             "What is the capital city of Brazil and its population?", "How many calories are in a banana smoothie?"]
ON_TOPIC = {"dpo": ["Why is the reference policy needed in the KL constraint?", "What value of beta was used for TL;DR summarization?", "How does DPO avoid fitting a reward model?"],
            "mixtral": ["How many experts are selected per token?", "What context length was Mixtral trained with?", "What is the gating network?"]}


@pytest.fixture(scope="module")
def papers(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
        yield {paper: session_manager.get(platform.analyze(path)["session_id"]).paper for paper, path in retrieval_real.pdf_paths(sorted(ON_TOPIC)).items()}


@pytest.mark.parametrize("paper", sorted(ON_TOPIC))
@pytest.mark.parametrize("question", OFF_TOPIC)
def test_an_off_topic_question_quotes_nothing(papers, paper, question):
    assert verified_passages(papers[paper], question) == []


@pytest.mark.parametrize(("paper", "question"), [(paper, question) for paper, questions in ON_TOPIC.items() for question in questions])
def test_an_on_topic_question_is_still_answered(papers, paper, question):
    assert verified_passages(papers[paper], question)
