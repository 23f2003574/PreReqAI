"""Review listings never name a fill-in-the-blank question's concept (18 Dec audit task 2): for a cloze item the concept label is the answer, and /api/review, /api/review/schedule and the
profile's review summary listed it beside the unanswered question. Concept questions are listed as before."""
import json
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from backend import learner_profile, spaced_review
from backend.main import app


@pytest.fixture()
def seeded(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path))
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "sessions"))
    client = TestClient(app, base_url="http://localhost")
    sid = client.post("/api/prerequisites/analyze", files={"paper": ("s.pdf", open("examples/prerequisites/sample-paper.pdf", "rb"), "application/pdf")}, data={"profile": "cz"}).json()["session_id"]
    cloze = client.get(f"/api/session/{sid}/paper-quiz").json()["questions"][0]
    client.post(f"/api/session/{sid}/paper-quiz/answer", json={"question_id": cloze["question_id"], "attempt": "wrong", "confidence": "high"})
    path = learner_profile.profile_path(str(tmp_path), "cz")
    learner_profile.record_quiz(path, "Softmax:1", "Softmax", "missed")
    full, _ = learner_profile.load_full(path)
    past = spaced_review.stamp(spaced_review.now() - timedelta(days=2))
    for entry in full["quiz"].values():
        entry["due"] = past
    learner_profile.save(path, full["known"], full["studied"], full["quiz"])
    return client, cloze["question_id"], full["quiz"][cloze["question_id"]]["concept"]


def test_the_due_list_the_schedule_and_the_profile_summary_do_not_name_a_cloze_concept(seeded):
    client, question_id, concept = seeded
    for url, pick in (("/api/review", lambda b: b["due"]), ("/api/review/schedule", lambda b: [i for d in b["days"] for i in d["items"]]), ("/api/profiles/cz", lambda b: b["reviews"]["due"])):
        body = client.get(url, params={"profile": "cz"}).json()
        rows = {r["question_id"]: r for r in pick(body)}
        assert rows[question_id]["concept"] is None and rows[question_id]["kind"] == "cloze", url
        assert rows["Softmax:1"]["concept"] == "Softmax"
    listing = client.get("/api/review", params={"profile": "cz"}).json()
    assert concept not in [c["concept"] for c in listing["concepts"]] and "Softmax" in [c["concept"] for c in listing["concepts"]]
    assert f'"concept": "{concept}"' not in json.dumps(client.get("/api/review/schedule", params={"profile": "cz"}).json()).replace('"concept": "Softmax"', "")


def test_the_cloze_can_still_be_served_and_graded_after_listing(seeded):
    client, question_id, concept = seeded
    served = client.get("/api/review/question", params={"question_id": question_id, "profile": "cz"}).json()
    assert "concept" not in served or served["concept"] is None
    reply = client.post("/api/review/answer", json={"question_id": question_id, "attempt": "x", "confidence": "low", "profile": "cz", "serving": served["serving"]}).json()
    assert reply["concept"] == concept  # named only with the verdict
