"""Learner-data exports carry the stored reveal records and an import restores them (17 Dec audit task 8): the profile file has held `reveals` since aaf2174, but both exports left
them out, so an export/import round trip reopened the reveal window. Older documents without them import as before; malformed entries are dropped by the existing _reveals check."""
import json
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from backend import learner_profile, spaced_review
from backend.main import app

pytestmark = pytest.mark.prereqai
client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
JSON = {"Content-Type": "application/json"}


@pytest.fixture
def path(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path))
    target = learner_profile.profile_path(str(tmp_path), "me")
    learner_profile.record_quiz(target, "Attention:1", "Attention", "knew", moment=spaced_review.now() - timedelta(days=3), graded={"correct": True, "confidence": "high", "answer_format": "choice"})
    learner_profile.record_reveal(target, "Attention:1")
    return target


def _graded(name):
    return client.get("/api/review/question", params={"question_id": "Attention:1", "profile": name}).json()["graded"]


def test_both_exports_include_every_stored_field_and_the_reveal(path):
    stored = json.loads(path.read_text())
    profile_export = client.get("/api/profiles/me/export").json()
    account_export = next(p for p in client.get("/api/me/export").json()["profiles"] if p["name"] == "me")
    for exported in (profile_export, account_export):
        assert set(stored) - {"format", "schema_version"} <= set(exported), (set(stored), set(exported))
        assert exported["reveals"] == stored["reveals"] and "Attention:1" in exported["reveals"]


def test_a_round_trip_restores_the_reveal_and_its_window_still_applies(path):
    assert _graded("me") is False  # revealed a moment ago: a review answer is not evidence
    document = client.get("/api/profiles/me/export").text
    assert client.post("/api/profiles/copy/import", content=document, headers=JSON).status_code == 200
    copy = learner_profile.profile_path(str(path.parent), "copy")
    assert learner_profile.load_reveals(copy) == learner_profile.load_reveals(path)
    assert _graded("copy") is False


def test_an_older_document_without_reveals_imports_and_a_replace_keeps_existing_reveals(path):
    document = json.loads(client.get("/api/profiles/me/export").text)
    document.pop("reveals")
    assert client.post("/api/profiles/old/import", content=json.dumps(document), headers=JSON).status_code == 200
    assert learner_profile.load_reveals(learner_profile.profile_path(str(path.parent), "old")) == {} and _graded("old") is True
    assert client.post("/api/profiles/me/import", params={"replace": "true"}, content=json.dumps(document), headers=JSON).status_code == 200
    assert "Attention:1" in learner_profile.load_reveals(path) and _graded("me") is False  # importing over a profile never reopens its window


def test_malformed_reveal_records_are_dropped_safely(path):
    document = json.loads(client.get("/api/profiles/me/export").text)
    good = document["reveals"]["Attention:1"]
    document["reveals"] = {"Attention:1": good, "bad id with spaces": good, "Softmax:1": "not a time", "Softmax:2": 7}
    assert client.post("/api/profiles/mixed/import", content=json.dumps(document), headers=JSON).status_code == 200
    assert learner_profile.load_reveals(learner_profile.profile_path(str(path.parent), "mixed")) == {"Attention:1": good}
    document["reveals"] = ["not", "an", "object"]
    assert client.post("/api/profiles/listed/import", content=json.dumps(document), headers=JSON).status_code == 200
    assert learner_profile.load_reveals(learner_profile.profile_path(str(path.parent), "listed")) == {}


def test_erasing_the_profile_removes_its_reveals(path):
    assert client.delete("/api/profiles/me", params={"confirm": "true"}).status_code in (200, 204)
    assert not path.exists() and learner_profile.load_reveals(path) == {}
