"""Fill-in-the-blank paper questions never show their own answer (17 Dec audit task 1): the served question carries no concept label, no prompt keeps the answer, the concept's name, an
alias, an initialism or a bracketed gloss of the blank, and spaced review of a stored cloze item conceals the same. The verdict still names the concept."""
import glob
import json
import re

import pytest
from fastapi.testclient import TestClient

from backend import learner_profile
from backend.main import app
from backend.platform import platform
from backend.session import session_manager
from backend.tutor import paper_quiz

pytestmark = pytest.mark.prereqai
PDFS = sorted(glob.glob("backend/prereqai_eval/*/pdfs/*.pdf")) + ["examples/prerequisites/sample-paper.pdf"]
client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)


@pytest.fixture(scope="module")
def sessions(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
        yield {path: platform.analyze(path)["session_id"] for path in PDFS}


def test_no_served_cloze_item_on_any_bundled_paper_can_be_answered_from_what_is_served(sessions):
    assert len(PDFS) == 7
    served_total = 0
    for path, sid in sessions.items():
        full = {q["question_id"]: q for q in paper_quiz.build(session_manager.get(sid))}
        served = client.get(f"/api/session/{sid}/paper-quiz").json()["questions"]
        served_total += len(served)
        for q in served:
            question = full[q["question_id"]]
            forms = paper_quiz.answer_forms(question["answer"], question["concept"], question["aliases"])
            assert "concept" not in q, (path, q)
            assert not paper_quiz.shows_answer(q["prompt"], forms), (path, q["prompt"])
            assert not paper_quiz.shows_answer(q.get("section") or "", forms), (path, q["section"])
            visible = " ".join(str(v) for v in q.values() if isinstance(v, str))
            words = re.findall(r"[A-Za-z][A-Za-z\-]*", visible)
            spans = {" ".join(words[i:i + n]) for n in (1, 2, 3, 4) for i in range(len(words) - n + 1)}
            assert not any(paper_quiz.check(question, span) for span in spans), (path, q["prompt"])
    assert served_total >= 40  # questions remain on every paper that had them (56 at the time of the fix, from 60)


def test_a_sentence_that_still_names_the_answer_after_blanking_is_rejected():
    def passage(sentence, term):
        return {"sentence": sentence, "matched_term": term, "passage_id": "p-1"}
    gloss = passage("Our main contribution is Direct Preference Optimization (DPO), a simple algorithm for training language models from human preferences.", "Direct Preference Optimization")
    alias = passage("We call this approach chain-of-thought prompting, and we show that chain of thought reasoning improves results on several arithmetic benchmarks.", "chain of thought")
    initials = passage("Grouped-query attention interpolates between multi-head and multi-query attention, and GQA keeps quality close to the multi-head baseline model.", "Grouped-query attention")
    plain = passage("Our main contribution is Direct Preference Optimization, a simple algorithm for training language models from human preferences without reinforcement learning.", "Direct Preference Optimization")
    assert paper_quiz._cloze(gloss) is not None  # without the concept, the old check passes it ...
    assert paper_quiz._cloze(gloss, "Direct Preference Optimization", ("DPO",)) is None  # ... with it, the bracketed abbreviation rejects it
    assert paper_quiz._cloze(gloss, "Direct Preference Optimization", ()) is None  # even when the registry lists no alias
    assert paper_quiz._cloze(alias, "Chain of Thought", ()) is None
    assert paper_quiz._cloze(initials, "Grouped-Query Attention", ()) is None
    assert paper_quiz._cloze(plain, "Direct Preference Optimization", ("DPO",))[1] == "Direct Preference Optimization"


def test_the_leak_checks_ignore_case_and_hyphens_but_not_short_lowercase_words():
    forms = paper_quiz.answer_forms("Attention Tokens", "Attention Tokens")
    assert "AT" in forms and not paper_quiz.shows_answer("we look at the model", forms) and paper_quiz.shows_answer("the AT layer", forms)
    assert paper_quiz.shows_answer("multi-query attention", paper_quiz.answer_forms("multi query attention"))
    assert paper_quiz.conceal("_____ (DPO) is simple; dpo needs no reward model", paper_quiz.answer_forms("Direct Preference Optimization", None, ("DPO",))) == "_____ (_____) is simple; _____ needs no reward model"


def test_a_stored_cloze_item_served_by_review_hides_its_concept_and_any_leaked_form(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path / "profiles"))
    with open("backend/prereqai_eval/benchmark/pdfs/dpo.pdf", "rb") as handle:
        sid = client.post("/api/prerequisites/analyze", files={"paper": ("dpo.pdf", handle, "application/pdf")}, data={"profile": "leak"}).json()["session_id"]
    question = paper_quiz.build(session_manager.get(sid))[0]
    assert client.get(f"/api/session/{sid}/paper-quiz").status_code == 200
    assert client.post(f"/api/session/{sid}/paper-quiz/answer", json={"question_id": question["question_id"], "attempt": "zzz", "confidence": "medium"}).json()["review"]["saved"] is True
    path = learner_profile.profile_path(learner_profile.configured_directory(), "leak")
    data = json.loads(path.read_text())
    data["quiz"][question["question_id"]]["paper_item"]["prompt"] = f"{question['prompt']} ({question['concept']})"  # a prompt stored before the checks, with the concept still in it
    path.write_text(json.dumps(data))
    served = client.get("/api/review/question", params={"question_id": question["question_id"], "profile": "leak"}).json()
    forms = paper_quiz.answer_forms(question["answer"], question["concept"], question["aliases"])
    assert served["status"] == "success" and "concept" not in served and not paper_quiz.shows_answer(served["question"], forms)
    assert not paper_quiz.shows_answer(served.get("section") or "", forms)
    body = client.post("/api/review/answer", json={"question_id": question["question_id"], "confidence": "high", "profile": "leak", "serving": served["serving"], "attempt": question["answer"]}).json()
    assert body["correct"] is True and body["concept"] == question["concept"] and body["quotation"] == " ".join(question["quotation"].split())
