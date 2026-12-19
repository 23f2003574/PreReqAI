"""Imported paper, claim and ordering questions are held to the concepts this installation could have recorded them for (19 Dec audit task 4): a cloze or claim item filed under an unknown
concept, an ordering item filed under anything but reading practice, a stored item of the wrong kind or whose blanked answer does not name its concept, and an interval beyond the schedule's
maximum are refused with a 422 naming the entry; every paper question PreReqAI itself records from a bundled paper still exports and re-imports."""
import json

import pytest
from fastapi.testclient import TestClient

from backend import learner_profile, spaced_review
from backend.main import app
from backend.platform import platform
from backend.session import session_manager
from backend.tutor import paper_quiz

pytestmark = pytest.mark.prereqai
HEADERS = {"Content-Type": "application/json"}
CLOZE = {"kind": "cloze", "prompt": "The ____ layer normalises scores.", "answer": "softmax", "quotation": "The softmax layer normalises scores.", "aliases": [], "page_number": 2}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path))
    monkeypatch.setenv("PREREQAI_CUSTOM_CONCEPTS", str(tmp_path / "custom_concepts.json"))
    return TestClient(app, base_url="http://localhost")


def entry(**changes):
    base = {"concept": "Softmax", "attempts": 1, "knew": 1, "missed": 0, "streak": 1, "last_outcome": "knew", "first_seen": "2026-12-01T00:00:00Z",
            "last_seen": "2026-12-01T00:00:00Z", "interval_hours": 24, "due": "2026-12-02T00:00:00Z"}
    return {**base, **changes}


def post(client, quiz, name="imp"):
    document = {"format": learner_profile.FORMAT, "schema_version": learner_profile.SCHEMA_VERSION, "known": [], "studied": [], "quiz": quiz}
    return client.post(f"/api/profiles/{name}/import", params={"replace": "true"}, content=json.dumps(document), headers=HEADERS)


@pytest.mark.parametrize("identifier, value, fragment", [
    ("paper~zzz:1", entry(concept="Bogus Concept"), "'Bogus Concept' is not a concept"),
    ("claim~q:1", entry(concept="Bogus Concept"), "'Bogus Concept' is not a concept"),
    ("order~p-0:1", entry(concept="Attention"), "ordering question belongs to"),
    ("paper~zzz:2", entry(paper_item={**CLOZE, "kind": "claim", "answer": "true"}), "holds a cloze item"),
    ("claim~q:2", entry(paper_item=CLOZE), "holds a claim item"),
    ("paper~zzz:3", entry(concept="Attention", paper_item=CLOZE), "does not name 'Attention'"),
    ("paper~zzz:4", entry(interval_hours=24 * spaced_review.MAX_INTERVAL_DAYS + 1), "outside what the schedule sets"),
    ("Softmax:1", entry(interval_hours=0), "outside what the schedule sets"),
])
def test_paper_evidence_under_a_concept_it_cannot_be_about_is_refused_naming_the_entry(client, identifier, value, fragment):
    response = post(client, {identifier: value})
    assert response.status_code == 422, response.text
    detail = json.dumps(response.json())
    assert identifier in detail and fragment in detail
    assert client.get("/api/profiles/imp").status_code == 404  # nothing stored


def test_valid_paper_claim_order_and_equation_entries_and_older_entries_without_items_import(client):
    quiz = {"paper~zzz:1": entry(paper_item=CLOZE), "paper~zzz:2": entry(), "claim~q:1": entry(concept="attention", paper_item={**CLOZE, "kind": "claim", "answer": "false"}),
            "order~p-0:1": entry(concept=paper_quiz.READING_PRACTICE), "equation~7:1": entry(concept="Direct Preference Optimization"),
            "Softmax:1": entry(interval_hours=24 * spaced_review.MAX_INTERVAL_DAYS)}
    assert post(client, quiz).status_code == 200


def test_a_confirmed_custom_concept_is_accepted_for_paper_evidence(client):
    assert client.post("/api/custom-concepts", json={"name": "Router Entropy", "aliases": ["gate entropy"]}).status_code in (200, 201)
    item = {**CLOZE, "answer": "gate entropy", "prompt": "The ____ is low.", "quotation": "The gate entropy is low."}
    assert post(client, {"paper~zzz:1": entry(concept="Router Entropy", paper_item=item)}).status_code == 200


@pytest.fixture(scope="module")
def dpo_session(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
        yield session_manager.get(platform.analyze("backend/prereqai_eval/benchmark/pdfs/dpo.pdf")["session_id"])


def test_every_cloze_and_claim_question_prereqai_records_exports_and_reimports(client, tmp_path, dpo_session):
    questions = [q for q in paper_quiz.build(dpo_session) + paper_quiz.build_comprehension(dpo_session) if learner_profile.paper_item(q)]
    assert {q["kind"] for q in questions} == {"cloze", "claim"}
    path = learner_profile.profile_path(str(tmp_path), "a")
    learner_profile.save(path, [], [], {})
    recorded = 0
    for question in questions:
        try:
            learner_profile.record_quiz(path, question["question_id"], question["concept"], "knew", paper_item=learner_profile.paper_item(question, "DPO"))
            recorded += 1
        except learner_profile.ProfileError as error:
            assert "not a concept PreReqAI knows" in str(error)  # record_quiz itself refuses such a concept, so it can never be exported
    assert recorded >= 10
    exported = client.get("/api/profiles/a/export").content
    response = client.post("/api/profiles/b/import", content=exported, headers=HEADERS)
    assert response.status_code == 200, response.text
