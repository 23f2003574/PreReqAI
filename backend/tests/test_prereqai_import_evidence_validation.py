"""An imported profile is held to what this installation could have recorded (18 Dec audit task 4): unknown or relabelled concept questions, unsupported question kinds, times in the
future, a due date before the first sighting and an impossible streak are refused with a 422 that names the entry; valid documents still import."""
import json
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from backend import learner_profile, spaced_review
from backend.main import app

HEADERS = {"Content-Type": "application/json"}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path))
    return TestClient(app, base_url="http://localhost")


def entry(**changes):
    base = {"concept": "Attention", "attempts": 3, "knew": 3, "missed": 0, "streak": 3, "last_outcome": "knew", "first_seen": "2026-12-01T00:00:00Z",
            "last_seen": "2026-12-02T00:00:00Z", "interval_hours": 24, "due": "2026-12-03T00:00:00Z"}
    return {**base, **changes}


def post(client, quiz, name="imp"):
    document = {"format": learner_profile.FORMAT, "schema_version": learner_profile.SCHEMA_VERSION, "known": [], "studied": [], "quiz": quiz}
    return client.post(f"/api/profiles/{name}/import", params={"replace": "true"}, content=json.dumps(document), headers=HEADERS)


def test_a_valid_document_and_an_export_round_trip_still_import(client):
    assert post(client, {"Attention:1": entry(), "Softmax:1": entry(concept="Softmax"), "claim~p-1:1": entry(concept="Attention")}).status_code == 200
    exported = client.get("/api/profiles/imp/export").text
    assert client.post("/api/profiles/copy/import", content=exported, headers=HEADERS).status_code == 200


@pytest.mark.parametrize("quiz, fragment", [
    ({"Bogus:99": entry(concept="Bogus")}, "no such concept question"),
    ({"Attention:9999": entry()}, "no such concept question"),
    ({"Softmax:1": entry(concept="Attention")}, "belongs to 'Softmax'"),
    ({"mystery~7:1": entry()}, "format is not supported"),
    ({"Attention:1": entry(last_seen="2999-01-01T00:00:00Z")}, "future"),
    ({"Attention:1": entry(first_seen="2999-01-01T00:00:00Z", last_seen="2999-01-02T00:00:00Z", due="2999-01-03T00:00:00Z")}, "future"),
    ({"Attention:1": entry(due="2020-01-01T00:00:00Z")}, "due before"),
    ({"Attention:1": entry(last_seen="2026-11-01T00:00:00Z")}, "last seen before"),
    ({"Attention:1": entry(streak=50)}, "streak"),
    ({"Attention:1": entry(last_outcome="missed")}, "streak"),
    ({"Attention:1": entry(knew=2, missed=1, attempts=3, streak=0, last_outcome="knew")}, "streak"),
    ({"Attention:1": entry(graded_attempts=1, graded_correct=1, graded_history=["1h@2999-01-01T00:00:00Z"])}, "future"),
])
def test_impossible_evidence_is_refused_naming_the_entry_and_nothing_is_stored(client, quiz, fragment):
    reply = post(client, quiz)
    assert reply.status_code == 422 and fragment in reply.json()["detail"] and next(iter(quiz)) in reply.json()["detail"]
    assert client.get("/api/profiles/imp").status_code == 404


def test_a_time_a_little_ahead_of_this_clock_is_accepted_but_not_an_hour_ahead(client):
    now = spaced_review.now()
    assert post(client, {"Attention:1": entry(first_seen=spaced_review.stamp(now - timedelta(days=1)), last_seen=spaced_review.stamp(now + timedelta(minutes=2)),
                                              due=spaced_review.stamp(now + timedelta(days=1)))}).status_code == 200
    assert post(client, {"Attention:1": entry(last_seen=spaced_review.stamp(now + timedelta(hours=1)))}).status_code == 422


def test_loading_a_profile_file_stays_tolerant(tmp_path):
    path = tmp_path / "old.json"
    document = {"format": learner_profile.FORMAT, "schema_version": 3, "known": [], "studied": [], "quiz": {"Gone:1": entry(concept="Gone")}}
    path.write_text(json.dumps(document))
    assert "Gone:1" in learner_profile.load_full(path)[0]["quiz"]
