"""The custom-prerequisite verification journey (19 Dec audit task 5): a prerequisite confirmed against an analysed paper is stored verified and enters plans; a sentence that occurs in the paper but does not name both
the custom concept and the prerequisite is refused, whether confirmed or verified later; an edge confirmed without a paper stays explicitly unverified and out of plans until verified; the CLI takes --session for both."""
import json

import pytest
from fastapi.testclient import TestClient

from backend import custom_concepts
from backend.cli import main
from backend.main import app
from backend.platform import platform
from backend.session import session_manager
from backend.tests import custom_paper_support

pytestmark = pytest.mark.prereqai
client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
URL = "/api/custom-concepts/prerequisites"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv(custom_concepts.ENV, str(tmp_path / "custom.json"))
    session_manager.sessions.clear()
    assert client.post("/api/custom-concepts", json={"name": "Sliding Window Cache", "aliases": ["SWC"]}).status_code == 200
    session = platform.analyze(str(custom_paper_support.build(tmp_path / "swc.pdf")))["session_id"]
    yield session
    session_manager.sessions.clear()


def body(**changes):
    return {"concept": "Sliding Window Cache", "prerequisite": "Probability", "quote": custom_paper_support.SENTENCE, **changes}


def edges():
    return client.get("/api/custom-concepts").json()["concepts"][0]["prerequisites"]


def test_the_proposal_the_page_shows_is_confirmed_with_its_session_and_enters_the_plan(env):
    from backend.concepts.custom_prerequisites import propose

    proposal = next(p for p in propose(session_manager.get(env).paper) if p["prerequisite"] == "Probability")  # the proposal the report carries
    assert proposal["sentence"] == custom_paper_support.SENTENCE
    done = client.post(URL, json=body(page_number=proposal["page_number"], section=proposal["section"], session_id=env))  # exactly what the page sends
    assert done.status_code == 200 and done.json()["prerequisite"]["verified"] is True and done.json()["prerequisite"]["verified_session"] == env
    assert custom_concepts.confirmed_rules() == {"Sliding Window Cache": ["Probability"]}


@pytest.mark.parametrize("quote", [custom_paper_support.UNRELATED, "Probability is used to weigh the keys of the cache.", "The Sliding Window Cache keeps memory use constant while the model reads longer inputs than before."])
def test_a_sentence_of_the_paper_that_does_not_name_both_is_refused_and_nothing_is_stored(env, quote):
    refused = client.post(URL, json=body(quote=quote, session_id=env))
    assert refused.status_code == 422 and "does not support the relationship" in json.dumps(refused.json())
    assert edges() == [] and custom_concepts.confirmed_rules() == {}


def test_an_alias_of_the_concept_counts_as_naming_it(env):
    assert client.post(URL, json=body(quote="We study the Sliding Window Cache for long sequence models.", session_id=env)).status_code == 422  # still no probability in it
    paper = session_manager.get(env).paper
    assert custom_concepts.verify_quote(paper, custom_paper_support.SENTENCE, None, ["Sliding Window Cache", "SWC"], ["Probability"])[0] == 1


def test_an_edge_confirmed_without_a_paper_stays_unverified_and_out_of_plans_until_verified(env):
    assert client.post(URL, json=body()).json()["prerequisite"]["verified"] is False
    assert custom_concepts.confirmed_rules() == {}
    verified = client.post(f"{URL}/verify", json={"concept": "Sliding Window Cache", "prerequisite": "Probability", "session_id": env})
    assert verified.status_code == 200 and verified.json()["prerequisite"]["verified"] is True and verified.json()["prerequisite"]["page_number"] == 1
    assert custom_concepts.confirmed_rules() == {"Sliding Window Cache": ["Probability"]}


def test_an_unverified_edge_with_an_unrelated_sentence_cannot_be_verified(env):
    assert client.post(URL, json=body(quote=custom_paper_support.UNRELATED)).status_code == 200  # no paper given: stored, unverified
    refused = client.post(f"{URL}/verify", json={"concept": "Sliding Window Cache", "prerequisite": "Probability", "session_id": env})
    assert refused.status_code == 422 and edges()[0]["verified"] is False and custom_concepts.confirmed_rules() == {}


def test_the_cli_confirms_and_verifies_against_a_session(env, capsys):
    assert main(["prerequisites", "custom-concept", "needs", "Sliding Window Cache", "--prerequisite", "Probability", "--quote", custom_paper_support.UNRELATED, "--session", env]) == 2
    assert "does not support the relationship" in capsys.readouterr().err and edges() == []
    assert main(["prerequisites", "custom-concept", "needs", "Sliding Window Cache", "--prerequisite", "Probability", "--quote", custom_paper_support.SENTENCE]) == 0
    assert "stored as unverified" in capsys.readouterr().out and custom_concepts.confirmed_rules() == {}
    assert main(["prerequisites", "custom-concept", "verify", "Sliding Window Cache", "--prerequisite", "Probability", "--session", env]) == 0
    assert "Verified: Sliding Window Cache needs Probability (page 1)" in capsys.readouterr().out and custom_concepts.confirmed_rules() == {"Sliding Window Cache": ["Probability"]}
    assert main(["prerequisites", "custom-concept", "verify", "Sliding Window Cache", "--prerequisite", "Probability"]) == 2  # verify needs a session
    assert main(["prerequisites", "custom-concept", "verify", "Sliding Window Cache", "--prerequisite", "Probability", "--session", "nope"]) == 2
    assert main(["prerequisites", "custom-concept", "unneeds", "Sliding Window Cache", "--prerequisite", "Probability"]) == 0
    capsys.readouterr()
    assert main(["prerequisites", "custom-concept", "needs", "Sliding Window Cache", "--prerequisite", "Probability", "--quote", custom_paper_support.SENTENCE, "--session", env, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["verified"] is True
