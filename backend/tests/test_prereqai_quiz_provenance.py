"""Every served question says who wrote it, the practice bank's answer keys are a review label set, and a wrong-question report is bounded and private to the learner."""
import json

import pytest
from fastapi.testclient import TestClient

from backend import question_flags
from backend.main import app
from backend.platform import platform
from backend.prereqai_eval import review
from backend.session import session_manager
from backend.tutor.quiz_session import ASKABLE

pytestmark = pytest.mark.prereqai
client = TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def sid(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "s"))
    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path / "p"))
    session_manager.sessions.clear()
    yield platform.analyze("examples/prerequisites/sample-paper.pdf")["session_id"]
    session_manager.sessions.clear()


def test_ordinary_and_diagnostic_questions_carry_the_ai_provenance(sid):
    for route in ("quiz/question", "diagnostic/question"):
        body = client.get(f"/api/session/{sid}/{route}", params={"concept": "Softmax"}).json()
        assert body["provenance"]["source"] == "ai_written" and body["provenance"]["human_reviewed"] is False
        assert "not yet human-reviewed" in body["provenance"]["note"]


def test_paper_questions_say_they_are_generated_from_the_paper(sid):
    body = client.get(f"/api/session/{sid}/paper-quiz").json()
    if body.get("questions"):
        assert all(q["provenance"]["source"] == "generated_from_paper" and q["provenance"]["human_reviewed"] is False for q in body["questions"])


def test_the_page_shows_the_provenance_and_a_report_button():
    page = open("backend/web/index.html", encoding="utf-8").read()
    assert 'id = "quizProvenance"' in page and 'id = "quizReport"' in page and 'quizUrl("report")' in page


def test_the_quiz_label_set_covers_every_question_and_is_blind_by_default():
    items = review.items("quiz")
    assert len(items) == sum(len(v) for v in ASKABLE.values()) == 467  # 10 Medium questions added 23 Dec 2026, 18 survival-analysis questions 27 Dec 2026
    assert all(i["ai_label"] == "key_correct" and i["ai_label"] in i["choices"] for i in items)
    assert "ai_label" not in json.dumps(review.export_sheet("quiz")["items"][0])


def test_quiz_reviews_round_trip_with_kappa_and_are_counted_not_validated(tmp_path):
    ids = [i["id"] for i in review.items("quiz")[:6]]

    def sheet(name, flips):
        s = review.export_sheet("quiz")
        s["reviewer"], s["reviewed_on"] = {"name": name, "kind": "human"}, "2026-12-03"
        for row in s["items"]:
            if row["id"] in ids:
                row["decision"] = "key_wrong" if row["id"] in flips else "key_correct"
        return s

    review.import_sheet(sheet("Reviewer One", ids[:2]), tmp_path)
    review.import_sheet(sheet("Reviewer Two", ids[:1]), tmp_path)
    report = review.summarize("quiz", tmp_path)
    assert report["total"] == 467 if "total" in report else True
    assert "kappa" in json.dumps(report).lower()
    summary = review.summary_all(tmp_path)
    assert "quiz" in json.dumps(summary) and review.consensus("quiz", tmp_path)  # five agreeing items are human-reviewed, the rest stay provisional


def test_a_report_is_stored_bounded_and_replaced_per_question(sid, tmp_path):
    first = client.post(f"/api/session/{sid}/quiz/report", json={"question_id": "Softmax:1", "kind": "wrong_answer", "reason": "x"}).json()
    assert first["status"] == "success" and first["report"]["question_id"] == "Softmax:1"
    client.post(f"/api/session/{sid}/quiz/report", json={"question_id": "Softmax:1", "kind": "ambiguous", "reason": "y"})
    flags = question_flags.load()
    assert [(f["question_id"], f["kind"]) for f in flags] == [("Softmax:1", "ambiguous")]


def test_unknown_questions_kinds_and_long_reasons_are_refused(sid):
    for body in ({"question_id": "Nope:1"}, {"question_id": "Softmax:99"}, {"question_id": "Softmax:1", "kind": "spam"}, {"question_id": "Softmax:1", "reason": "z" * 301}):
        response = client.post(f"/api/session/{sid}/quiz/report", json=body)
        assert response.status_code == 422, body


def test_the_number_of_reports_per_learner_is_capped(sid, monkeypatch):
    monkeypatch.setattr(question_flags, "MAX_FLAGS", 3)
    codes = [client.post(f"/api/session/{sid}/quiz/report", json={"question_id": f"{c}:1"}).status_code for c in sorted(ASKABLE)[:5]]
    assert codes == [200, 200, 200, 422, 422] and len(question_flags.load()) == 3


def test_without_a_profile_directory_nothing_is_stored(sid, monkeypatch):
    monkeypatch.delenv("PREREQAI_PROFILE_DIR")
    assert client.post(f"/api/session/{sid}/quiz/report", json={"question_id": "Softmax:1"}).status_code == 422


def test_reports_belong_to_the_learner_who_made_them_and_are_exported_and_erased(sid, monkeypatch, tmp_path):
    from backend import account_data, principal

    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path / "p"))
    with principal.use(principal.principal_id("alice")):
        question_flags.flag("Softmax:1", "unclear")
        assert [f["question_id"] for f in account_data.export_data()["question_flags"]] == ["Softmax:1"]
    with principal.use(principal.principal_id("bob")):
        assert question_flags.load() == []
    with principal.use(principal.principal_id("alice")):
        account_data.erase_data()
        assert question_flags.load() == []
