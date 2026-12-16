"""Paper comprehension items carry unique ids and never serve one sentence twice (the 16 Dec audit found a true sentence and its altered copy sharing one id in DPO and Mixtral)."""
import re
from collections import Counter

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.platform import platform
from backend.session import session_manager
from backend.tutor import paper_quiz

pytestmark = pytest.mark.prereqai
PDFS = {**{n: f"backend/prereqai_eval/benchmark/pdfs/{n}.pdf" for n in ("dpo", "mixtral", "chain-of-thought")},
        **{n: f"backend/prereqai_eval/heldout/pdfs/{n}.pdf" for n in ("mistral-7b", "constitutional-ai", "gqa")}, "sample": "examples/prerequisites/sample-paper.pdf"}
client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)


@pytest.fixture(scope="module")
def sessions(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
        yield {name: platform.analyze(path)["session_id"] for name, path in PDFS.items()}


def test_no_bundled_paper_has_a_duplicate_id_or_a_shared_claim_quotation(sessions):
    for name, sid in sessions.items():
        questions = paper_quiz.build_comprehension(session_manager.get(sid))
        ids = Counter(q["question_id"] for q in questions)
        assert [i for i, n in ids.items() if n > 1] == [], name
        quotes = Counter(" ".join(q["quotation"].split()) for q in questions if q["kind"] == "claim")
        assert [q for q, n in quotes.items() if n > 1] == [], name


def test_grading_records_the_concept_of_the_item_that_was_served(sessions):
    for name in ("dpo", "mixtral"):
        sid = sessions[name]
        session = session_manager.get(sid)
        for question in [q for q in paper_quiz.build_comprehension(session) if q["kind"] == "claim"]:
            verdict = client.post(f"/api/session/{sid}/paper-quiz/answer", json={"question_id": question["question_id"], "attempt": question["answer"], "confidence": "medium"}).json()["verdict"]
            assert verdict["concept"] == question["concept"] and verdict["correct"] is True, (name, question["question_id"])


def test_a_false_claim_never_swaps_an_abbreviation_inside_brackets(sessions):
    for name, sid in sessions.items():
        for question in paper_quiz.build_comprehension(session_manager.get(sid)):
            if question["kind"] == "claim" and question["answer"] == "false":
                shown = question["prompt"].split(": ", 1)[1]
                quoted = " ".join(question["quotation"].split())
                start = next(i for i, (a, b) in enumerate(zip(shown, quoted)) if a != b)
                assert not re.search(r"\([^()]*$", shown[:start]) or ")" in shown[:start][shown[:start].rfind("("):], (name, shown)


def test_the_parenthetical_rule_is_structural():
    sentence = "the MoE layer replaces the feed-forward (FFN) sub-block of the transformer block"
    start = sentence.index("FFN")
    assert paper_quiz._parenthetical(sentence, start, start + 3)
    start = sentence.index("transformer")
    assert not paper_quiz._parenthetical(sentence, start, start + 11)
