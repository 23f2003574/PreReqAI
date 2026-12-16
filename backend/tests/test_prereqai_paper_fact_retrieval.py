"""Questions about a paper's own facts are answered from the sentence that states them, never from the title page."""

import re

import pytest

from backend.platform import platform
from backend.prereqai_eval import retrieval_real
from backend.session import session_manager
from backend.tutor import grounding
from backend.tutor.grounding import verified_passages

QUESTIONS = [
    ("dpo", "What learning rate did DPO use?", r"learning rate"),
    ("dpo", "What batch size did DPO use?", r"batch size of"),
    ("dpo", "What value of beta was used for TL;DR summarization?", r"β = 0.5"),
    ("mistral-7b", "What is the window size of Mistral?", r"W = 4096|window size"),
    ("gqa", "How many groups does GQA use?", r"8 groups"),
]


@pytest.fixture(scope="module")
def papers(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
        paths = retrieval_real.pdf_paths(sorted({paper for paper, _, _ in QUESTIONS}))
        yield {paper: session_manager.get(platform.analyze(path)["session_id"]).paper for paper, path in paths.items()}


@pytest.mark.parametrize(("paper", "question", "answer"), QUESTIONS)
def test_the_sentence_that_states_the_fact_is_among_the_first_three_quotes(papers, paper, question, answer):
    found = verified_passages(papers[paper], question, 3)
    assert any(re.search(answer, " ".join(passage["sentence"].split())) for passage in found), [p["sentence"] for p in found]


@pytest.mark.parametrize(("paper", "question", "answer"), QUESTIONS)
def test_no_quote_comes_from_the_title_page_or_the_references(papers, paper, question, answer):
    for passage in verified_passages(papers[paper], question, 4):
        assert grounding.answerable_section(passage["section"]), passage


def test_the_paper_s_own_subject_is_not_a_reason_to_quote_a_sentence():
    dpo = {c.name: c for c in grounding.ConceptRegistry().all()}["Direct Preference Optimization"]
    assert grounding.pervasive(dpo, ["DPO is simple.", "DPO is stable.", "We use DPO here.", "A learning rate of 1e-6 was used."])
    assert not grounding.pervasive(dpo, ["RLHF is costly.", "PPO is unstable.", "We use DPO here.", "A learning rate of 1e-6 was used.", *["Other text."] * 8])


def test_front_matter_and_bibliography_are_not_answerable():
    assert not grounding.answerable_section("Front Matter")
    assert not grounding.answerable_section("References")
    assert grounding.answerable_section("4 Experiments")
