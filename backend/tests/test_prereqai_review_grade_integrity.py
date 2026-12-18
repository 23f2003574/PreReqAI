"""A self-graded review moves a question's schedule, never its concept, and never creates a question (17 Dec audit task 3): the stored entry is the authority on the concept,
a conflicting concept is refused with 422, an unknown question with 404, and nothing is written either way."""
import json
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from backend import learner_profile, spaced_review
from backend.main import app

pytestmark = pytest.mark.prereqai
client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)


@pytest.fixture
def path(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path))
    target = learner_profile.profile_path(str(tmp_path), "rv")
    learner_profile.save(target, [], [], {})
    for number in (1, 2):
        learner_profile.record_quiz(target, f"Attention:{number}", "Attention", "knew", moment=spaced_review.now() - timedelta(days=3), graded={"correct": True, "confidence": "high", "answer_format": "choice"})  # answered three days ago, so both are due
    return target


def _grade(**body):
    return client.post("/api/review/grade", json={"profile": "rv", "grade": "easy", **body})


def test_a_conflicting_concept_is_refused_and_changes_nothing(path):
    before = path.read_bytes()
    for concept in ("Calculus", "Softmax", "Linear Algebra"):
        reply = _grade(question_id="Attention:1", concept=concept)
        assert reply.status_code == 422 and "never changes a question's concept" in reply.json()["detail"], reply.json()
    assert path.read_bytes() == before
    assert [m["concept"] for m in client.get("/api/profiles/rv").json()["mastery"]] == ["Attention"]


def test_an_unknown_question_is_404_and_creates_no_entry(path):
    before = path.read_bytes()
    for body in ({"question_id": "Softmax:1", "concept": "Softmax"}, {"question_id": "Softmax:2"}, {"question_id": "paper~p-abc:1", "concept": "Attention"}):
        assert _grade(**body).status_code == 404, body
    assert path.read_bytes() == before and set(json.loads(before)["quiz"]) == {"Attention:1", "Attention:2"}


def test_a_valid_grade_moves_the_schedule_only_with_or_without_the_concept(path):
    entry = learner_profile.load_full(path)[0]["quiz"]["Attention:1"]
    for body in ({"question_id": "Attention:1", "concept": "Attention"}, {"question_id": "Attention:1", "concept": "attention"}, {"question_id": "Attention:1"}):
        reply = _grade(**body).json()
        assert reply["status"] == "success" and reply["concept"] == "Attention" and reply["evidence"] == "self_reported", reply
    after = learner_profile.load_full(path)[0]["quiz"]["Attention:1"]
    assert after["concept"] == "Attention" and after["due"] != entry["due"] and after.get("graded_attempts") == entry.get("graded_attempts")
    exported = client.get("/api/profiles/rv/export").json()["quiz"]
    assert {k: v["concept"] for k, v in exported.items()} == {"Attention:1": "Attention", "Attention:2": "Attention"}


def test_the_library_keeps_the_stored_concept_too(path):
    with pytest.raises(learner_profile.ProfileError):
        learner_profile.record_review(path, "Attention:1", "Calculus", "good")
    with pytest.raises(learner_profile.UnknownQuestion):
        learner_profile.record_review(path, "Softmax:1", "Softmax", "good", existing_only=True)
    assert learner_profile.record_review(path, "Attention:2", None, "good")["concept"] == "Attention"


def test_the_openapi_contract_makes_the_concept_optional():
    schema = client.get("/openapi.json").json()["components"]["schemas"]["ReviewGrade"]
    assert "concept" not in schema.get("required", []) and set(schema["required"]) == {"question_id", "grade"}
