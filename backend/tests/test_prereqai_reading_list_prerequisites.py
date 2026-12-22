"""The reading list ranks for the learner's plan (23 Dec 2026): a work cited where the paper uses a prerequisite still in the plan gains WEIGHT_PLANNED per prerequisite and says so, and a subject the learner
has studied lifts nothing. Before, Mixtral's list put the DPO paper first (its citing sentences name DPO and SFT, which are not in the plan) and "Attention is all you need" fourth."""
import pytest

from backend import learning_services
from backend.platform import platform
from backend.reading_list import WEIGHT_PLANNED, build_reading_list
from backend.session import session_manager

pytestmark = pytest.mark.prereqai


@pytest.fixture(scope="module")
def session(tmp_path_factory):
    patch = pytest.MonkeyPatch()
    patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
    session_manager.sessions.clear()
    yield session_manager.get(platform.analyze("backend/prereqai_eval/benchmark/pdfs/mixtral.pdf")["session_id"])
    session_manager.sessions.clear()
    patch.undo()


def titles(items):
    return [(item["title"] or item["reference"]) for item in items]


def test_without_a_plan_the_list_is_the_papers_own(session):
    plain = build_reading_list(session.paper)
    assert all(item["prerequisites"] == [] and "in your plan" not in item["reason"] for item in plain)


def test_the_learners_list_puts_works_on_planned_prerequisites_first_and_says_why(session):
    items = learning_services.reading_list(session)
    top = items[:3]
    assert any(t.startswith("Attention is all you need") for t in titles(top))
    assert all(item["prerequisites"] for item in top) and all("in your plan" in item["reason"] for item in top)
    assert not titles(items)[0].startswith("Direct Preference Optimization")


def test_each_planned_prerequisite_adds_its_weight(session):
    plain = {item["reference_number"]: item["score"] for item in build_reading_list(session.paper, 50)}
    for item in build_reading_list(session.paper, 50, planned=["Transformer", "Softmax"]):
        assert item["score"] == pytest.approx(plain[item["reference_number"]] + WEIGHT_PLANNED * len(item["prerequisites"]))
        assert set(item["prerequisites"]) <= {"Transformer", "Softmax"}


def test_a_known_subject_lifts_nothing(session):
    known = build_reading_list(session.paper, 50, planned=["Transformer"], known=["transformer"])
    assert all(item["prerequisites"] == [] for item in known)
    assert [i["reference_number"] for i in known] == [i["reference_number"] for i in build_reading_list(session.paper, 50)]


def test_the_api_serves_the_learners_list(session):
    from fastapi.testclient import TestClient
    from backend.main import app

    body = TestClient(app, base_url="http://localhost").get(f"/api/session/{session.session_id}/reading-list").json()
    assert body["reading_list"][0]["prerequisites"] and "in your plan" in body["reading_list"][0]["reason"]
