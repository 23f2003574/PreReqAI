"""A custom prerequisite's quotation is checked against the paper (18 Dec audit task 13). With a session_id the quote must be an exact sentence of that paper, on the page given, and the edge is stored verified with the
paper's own page and section; without one it is stored as unverified, listed, left out of every plan, and verifiable later. An unknown session and a fabricated or mis-paged quote are refused with a 422 and store nothing."""
import pytest
from fastapi.testclient import TestClient

from backend import custom_concepts
from backend.main import app
from backend.platform import platform
from backend.prerequisites.prerequisite_detector import PrerequisiteDetector
from backend.models import Paper
from backend.models.concept import DetectedConcept
from backend.session import session_manager
from backend.sentences import split_sentences  # noqa: F401
from backend.tests import custom_paper_support

pytestmark = pytest.mark.prereqai
client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
URL = "/api/custom-concepts/prerequisites"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv(custom_concepts.ENV, str(tmp_path / "custom.json"))
    session_manager.sessions.clear()
    client.post("/api/custom-concepts", json={"name": "Sliding Window Cache"})
    session_id = platform.analyze(str(custom_paper_support.build(tmp_path / "swc.pdf")))["session_id"]  # a paper whose sentence says that the custom concept builds on probability (since 19 Dec the quote must name both)
    paper = session_manager.get(session_id).paper
    sentence = custom_paper_support.SENTENCE
    paragraph = next(p for p in paper.paragraphs if sentence in " ".join(p.content.split()))
    yield {"session": session_id, "sentence": sentence, "page": paragraph.page_number, "section": paragraph.section_title}
    session_manager.sessions.clear()


def post(body):
    return client.post(URL, json={"concept": "Sliding Window Cache", "prerequisite": "Probability", **body})


def stored():
    return client.get("/api/custom-concepts").json()["concepts"][0]["prerequisites"]


def plan():
    paper = Paper(source_path="x.pdf", metadata=None)
    paper.concepts = [DetectedConcept(name="Sliding Window Cache", domain="custom", occurrences=3)]
    return [p.concept for p in PrerequisiteDetector().detect(paper).prerequisites]


def test_an_exact_sentence_of_the_session_paper_is_stored_verified_with_its_page(env):
    done = post({"quote": env["sentence"], "session_id": env["session"]})
    assert done.status_code == 200
    edge = done.json()["prerequisite"]
    assert edge["verified"] is True and edge["page_number"] == env["page"] and edge["quote"] == env["sentence"][:400] and edge["verified_session"] == env["session"]
    assert plan() == ["Probability"]


def test_the_quote_is_checked_whatever_its_whitespace_and_the_page_when_given(env):
    assert post({"quote": "  " + env["sentence"].replace(" ", "  ", 1) + " ", "session_id": env["session"], "page_number": env["page"]}).status_code == 200


def test_a_fabricated_quote_is_refused_and_nothing_is_stored(env):
    refused = post({"quote": "Sliding window caches build on probability in every possible way.", "session_id": env["session"]})
    assert refused.status_code == 422 and "not a sentence of that paper" in str(refused.json())
    assert stored() == [] and plan() == []


def test_a_quote_on_the_wrong_page_is_refused(env):
    assert post({"quote": env["sentence"], "session_id": env["session"], "page_number": env["page"] + 7}).status_code == 422 and stored() == []


def test_an_empty_or_unknown_session_is_refused(env):
    assert post({"quote": env["sentence"], "session_id": "no-such-session"}).status_code == 422
    assert post({"quote": "", "session_id": env["session"]}).status_code == 422
    assert stored() == []


def test_without_a_session_the_edge_is_unverified_visible_and_in_no_plan(env):
    done = post({"quote": "Sliding window caches build on probability."})
    assert done.status_code == 200 and done.json()["prerequisite"]["verified"] is False and "unverified" in done.json()["note"]
    assert stored()[0]["verified"] is False and stored()[0]["quote"] == "Sliding window caches build on probability."
    assert custom_concepts.confirmed_rules() == {} and plan() == []


def test_an_unverified_edge_can_be_verified_later_and_then_enters_plans(env):
    post({"quote": env["sentence"]})
    assert plan() == []
    refused = client.post(URL + "/verify", json={"concept": "Sliding Window Cache", "prerequisite": "Probability", "session_id": "no-such-session"})
    assert refused.status_code == 422 and stored()[0]["verified"] is False
    done = client.post(URL + "/verify", json={"concept": "Sliding Window Cache", "prerequisite": "Probability", "session_id": env["session"]})
    assert done.status_code == 200 and done.json()["prerequisite"]["verified"] is True and stored()[0]["page_number"] == env["page"]
    assert plan() == ["Probability"]


def test_a_fabricated_unverified_quote_never_verifies(env):
    post({"quote": "It is well known that sliding window caches need probability."})
    refused = client.post(URL + "/verify", json={"concept": "Sliding Window Cache", "prerequisite": "Probability", "session_id": env["session"]})
    assert refused.status_code == 422 and stored()[0]["verified"] is False and plan() == []


def test_an_edge_in_a_store_written_before_verification_is_read_as_unverified(env, tmp_path):
    import json

    path = tmp_path / "custom.json"
    data = json.loads(path.read_text())
    data["concepts"][0]["prerequisites"] = [{"name": "Probability", "quote": "old quote", "page_number": 1, "section": "", "confirmed_on": "2026-01-01"}]
    path.write_text(json.dumps(data))
    assert stored()[0]["verified"] is False and custom_concepts.confirmed_rules() == {}


def test_the_openapi_contract_lists_the_session_field_and_the_verify_route():
    spec = client.get("/openapi.json").json()
    assert "session_id" in spec["components"]["schemas"]["NewPrerequisite"]["properties"] and URL + "/verify" in spec["paths"]
