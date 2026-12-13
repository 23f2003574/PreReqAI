"""Imported answers are never exported as real.

Before this fix a learner could import a profile document claiming any graded history, record consent and export it as a "real" attempt log: an import of two perfect questions came back as 12 real
events. Now an import tags each question with assessed answers `imported_at`; a real export leaves those questions out (and refuses when nothing is left), other provenances keep them marked."""
import json
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from backend import learner_profile, spaced_review
from backend.main import app
from backend.prereqai_eval import predictive

pytestmark = pytest.mark.prereqai
ALICE = "alice-token-123456"
A = {"Authorization": f"Bearer {ALICE}"}
CONSENT = {"statement": "learner agreed to research use of their attempts"}
REAL = {"provenance": "real", "provenance_evidence": "collected in a classroom pilot"}


@pytest.fixture
def server(tmp_path, monkeypatch):
    for name in ("PREREQAI_API_TOKEN", "PREREQAI_API_TOKEN_NEXT", "PREREQAI_REQUIRE_AUTH"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PREREQAI_API_TOKENS", f"alice:{ALICE}")
    for name, folder in (("PREREQAI_SESSION_DIR", "s"), ("PREREQAI_PROFILE_DIR", "p"), ("PREREQAI_AUTH_DIR", "a")):
        monkeypatch.setenv(name, str(tmp_path / folder))
    (tmp_path / "p").mkdir(mode=0o700)
    return TestClient(app, base_url="http://127.0.0.1:8000")


def _entry(concept, answers=6):
    history = [f"1h@2026-11-{day:02d}T10:00:00Z" for day in (1, 2, 5, 8, 12, 20)[:answers]]
    return {"concept": concept, "attempts": answers, "knew": answers, "missed": 0, "streak": answers, "last_outcome": "knew", "first_seen": "2026-11-01T10:00:00Z", "last_seen": "2026-11-20T10:00:00Z",
            "interval_hours": 72.0, "due": "2026-12-25T10:00:00Z", "graded_attempts": answers, "graded_correct": answers, "graded_streak": answers, "high_confidence_right": answers,
            "high_confidence_wrong": 0, "graded_history": history, "answer_formats": {"choice": answers}}


def _document(**quiz):
    return {"format": learner_profile.FORMAT, "schema_version": learner_profile.SCHEMA_VERSION, "known": [], "studied": [], "quiz": quiz or {"Softmax:1": _entry("Softmax"), "Softmax:2": _entry("Softmax")}}


def _import(client, document, name="me", replace=False):
    return client.post(f"/api/profiles/{name}/import" + ("?replace=true" if replace else ""), content=json.dumps(document), headers={**A, "Content-Type": "application/json"})


def _quiz(client, name="me"):
    return client.get(f"/api/profiles/{name}/export", headers=A).json()["quiz"]


def test_an_imported_history_is_refused_as_real_evidence(server):
    assert _import(server, _document()).status_code == 200
    assert all(entry.get("imported_at") for entry in _quiz(server).values())
    assert server.put("/api/profiles/me/consent", json=CONSENT, headers=A).status_code == 200
    response = server.post("/api/profiles/me/attempt-log", json=REAL, headers=A)
    assert response.status_code == 422, response.text  # was 200 with 12 "real" events
    assert "imported" in response.json()["error"]["message"]


def test_other_provenances_keep_imported_answers_but_mark_them(server):
    _import(server, _document())
    document = server.post("/api/profiles/me/attempt-log", json={"provenance": "synthetic"}, headers=A).json()
    assert len(document["events"]) == 12 and {event["origin"] for event in document["events"]} == {"imported"}
    assert predictive.validate(document)


def test_a_real_export_keeps_answers_given_here_and_counts_the_imported_questions_it_left_out():
    moment = spaced_review.parse_time("2026-12-01T09:00:00Z")
    quiz = learner_profile.mark_imported({"Softmax:1": _entry("Softmax")}, moment)
    quiz["Attention:1"] = _entry("Attention", 3)  # answered in this installation: no tag
    document = predictive.export_documents([("me", {"quiz": quiz})], "real", "pilot", "salt", {"statement": "agreed to research use", "recorded_on": "2026-12-01"})
    assert {event["question_id"] for event in document["events"]} == {"Attention:1"} and len(document["events"]) == 3
    assert document["export"]["excluded_imported_questions"] == 1
    assert "origin" not in document["events"][0]


def test_the_tag_survives_new_answers_a_reexport_and_a_reimport(server):
    _import(server, _document())
    first = _quiz(server)["Softmax:1"]["imported_at"]
    later = spaced_review.update(_quiz(server)["Softmax:1"], "Softmax", "knew", spaced_review.parse_time("2026-12-20T10:00:00Z"), {"correct": True, "confidence": "medium"})
    assert later["imported_at"] == first and later["graded_attempts"] == 7  # answering again does not launder the imported answers
    graded = spaced_review.graded_update(later, "Softmax", "good", spaced_review.parse_time("2026-12-21T10:00:00Z"), graded={"correct": True, "confidence": "medium"})
    assert graded["imported_at"] == first
    exported = server.get("/api/profiles/me/export", headers=A).json()
    stripped = {**exported, "quiz": {k: {f: v for f, v in e.items() if f != "imported_at"} for k, e in exported["quiz"].items()}}  # deleting the tag by hand before importing again does not help
    assert _import(server, stripped, name="again").status_code == 200
    assert all(entry.get("imported_at") for entry in _quiz(server, "again").values())
    assert _import(server, exported, name="third").status_code == 200
    assert _quiz(server, "third")["Softmax:1"]["imported_at"] == first  # the first import time is kept


def test_mark_imported_leaves_entries_without_assessed_answers_alone():
    plain = {k: v for k, v in _entry("Softmax").items() if not k.startswith(("graded", "high_confidence", "answer_formats"))}
    marked = learner_profile.mark_imported({"Softmax:1": plain, "Softmax:2": _entry("Softmax")}, spaced_review.parse_time("2026-12-01T09:00:00Z"))
    assert "imported_at" not in marked["Softmax:1"] and marked["Softmax:2"]["imported_at"] == "2026-12-01T09:00:00Z"


def test_a_malformed_import_time_is_refused():
    bad = _document(**{"Softmax:1": {**_entry("Softmax"), "imported_at": "yesterday"}})
    with pytest.raises(learner_profile.ProfileError):
        learner_profile.parse_full(json.dumps(bad).encode())


def test_the_command_line_export_refuses_an_all_imported_profile(tmp_path):
    path = tmp_path / "me.json"
    path.write_text(json.dumps({**_document(), "quiz": learner_profile.mark_imported(_document()["quiz"], spaced_review.parse_time("2026-12-01T09:00:00Z"))}), encoding="utf-8")
    result = subprocess.run([sys.executable, "-B", "-m", "backend.prereqai_eval", "--export-log", "--profile", str(path), "--provenance", "real", "--provenance-evidence", "pilot",
                             "--consent-statement", "agreed to research use", "--consent-date", "2026-12-01"], capture_output=True, text=True, timeout=300)
    assert result.returncode == 1 and "imported" in result.stderr, result.stderr
