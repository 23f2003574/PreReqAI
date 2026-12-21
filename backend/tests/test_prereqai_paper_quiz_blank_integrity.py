"""A paper cloze never blanks a fragment of a hyphenated token ('_____-4' for GPT-4), keeps whole compound terms, and a paper that yields few questions says the quiz covers only part of it."""
import re

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.platform import platform
from backend.session import session_manager
from backend.tutor import paper_quiz

pytestmark = pytest.mark.prereqai
FRAGMENT = re.compile(r"_____-[A-Za-z0-9]|[A-Za-z0-9]-_____")


def passage(sentence, term):
    return {"sentence": sentence, "matched_term": term, "passage_id": "p-x"}


@pytest.mark.parametrize("sentence,term,whole", [
    ("Win rates were computed by GPT-4 for the Anthropic-HH one-step dialogue task, where the judge compared two answers.", "GPT", "GPT-4"),
    ("We compare the model against Finetuned GPT-3 and the prior best systems from the earlier published study.", "GPT", "GPT-3"),
    ("The oracle learns from the ground truth reward function available in the controlled sentiment setting with PPO-GT as baseline.", "PPO", "PPO-GT"),
])
def test_a_term_inside_a_hyphenated_token_blanks_the_whole_token(sentence, term, whole):
    prompt, answer = paper_quiz._cloze(passage(sentence, term))
    assert answer == whole and not FRAGMENT.search(prompt) and whole not in prompt


def test_a_term_in_two_different_hyphenated_tokens_makes_no_question():
    assert paper_quiz._cloze(passage("Both GPT-3 and GPT-4 were evaluated on the same benchmark with identical prompts and settings here.", "GPT")) is None


def test_a_whole_compound_term_and_a_plain_term_still_make_questions():
    made = paper_quiz._cloze(passage("Chain-of-thought prompting enables large language models to solve challenging math problems step by step.", "Chain-of-thought"))
    assert made and made[1] == "Chain-of-thought" and made[0].startswith("_____ prompting")
    plain = paper_quiz._cloze(passage("The policy is optimised with a simple classification loss on preference pairs, without any reward model at all.", "classification loss"))
    assert plain and not FRAGMENT.search(plain[0])


def test_a_sparse_quiz_says_it_is_partial():
    assert paper_quiz.coverage_note(3).strip().startswith("Only 3 questions") and paper_quiz.coverage_note(1).count("question ") == 1
    assert paper_quiz.coverage_note(0) == "" and paper_quiz.coverage_note(paper_quiz.SPARSE) == ""


@pytest.fixture
def sessions(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path))
    session_manager.sessions.clear()
    yield lambda name: platform.analyze(f"backend/prereqai_eval/benchmark/pdfs/{name}.pdf")["session_id"]
    session_manager.sessions.clear()


def quiz(session):
    return TestClient(app, base_url="http://localhost").get(f"/api/session/{session}/paper-quiz").json()


def test_no_served_question_has_a_hyphen_fragment_blank(sessions):
    for name in ("dpo", "chain-of-thought", "mixtral"):
        body = quiz(sessions(name))
        assert body["questions"] and not [q["prompt"] for q in body["questions"] if FRAGMENT.search(q["prompt"])]


def test_the_short_paper_quiz_carries_the_coverage_note(sessions):
    short = quiz(sessions("chain-of-thought"))
    assert len(short["questions"]) < paper_quiz.SPARSE and "covers only part of it" in short["note"]
    assert "covers only part" not in quiz(sessions("dpo"))["note"]


def test_a_whole_token_answer_still_imports_as_evidence_for_its_alias_concept():
    from backend import learner_profile

    known = {learner_profile.key("Large Language Model"): ("Large Language Model", ("GPT",))}
    refused = []

    def check(answer):
        refused.clear()
        learner_profile._check_paper_entry("paper~p-x:1", {"concept": "Large Language Model", "paper_item": {"kind": "cloze", "answer": answer, "aliases": []}}, refused.append, known)
        return refused[:]

    assert check("GPT-4") == [] and check("GPT") == []
    assert check("Softmax") and check("GPT4o")  # an unrelated answer, or a token that only contains the letters, is still refused
