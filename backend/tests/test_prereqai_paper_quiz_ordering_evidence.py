"""Ordering items are reading practice: answering them never files a section heading ("3 Preliminaries") as a learner concept, and never produces a profile warning (16 Dec audit task 7)."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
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
        patch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path_factory.mktemp("profiles")))
        found = {}
        for name, path in PDFS.items():
            with open(path, "rb") as handle:
                found[name] = client.post("/api/prerequisites/analyze", files={"paper": (f"{name}.pdf", handle, "application/pdf")}, data={"profile": f"reader-{name}"}).json()["session_id"]
        yield found


def test_no_ordering_answer_creates_a_section_title_concept_or_a_profile_warning(sessions):
    answered = 0
    for name, sid in sessions.items():
        session = session_manager.get(sid)
        titles = {p.section_title for p in session.paper.paragraphs if p.section_title}
        for question in [q for q in paper_quiz.build_comprehension(session) if q["kind"] == "order"]:
            assert question["concept"] == paper_quiz.READING_PRACTICE and question["concept"] not in titles, name
            body = client.post(f"/api/session/{sid}/paper-quiz/answer", json={"question_id": question["question_id"], "attempt": question["answer"], "confidence": "medium"}).json()
            assert body["verdict"]["evidence"] == "reading" and body["verdict"]["section"] == question["section"] and body["verdict"]["correct"] is True
            assert "warning" not in body["review"] and body["review"]["recorded"] is False
            rows = {row["concept"] for row in body["progress"]["concepts"]}
            assert not rows & titles and paper_quiz.READING_PRACTICE not in rows
            answered += 1
    assert answered >= 2  # DPO, Mistral and Constitutional AI each serve ordering items
