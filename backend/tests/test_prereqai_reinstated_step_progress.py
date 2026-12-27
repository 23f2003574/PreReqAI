"""A subject the learner called known, then failed, is planned again, and it is a step like any other (audit 24 Dec 2026): it could not be marked studied (HTTP 422, "not a concept in
this session's study plan"), the progress list left it out (4 items against the plan's 5), and with the four other steps studied the page said "Ready to Read" with 31.8 h still planned."""
import re

import pytest
from fastapi.testclient import TestClient

from backend import mastery_model
from backend.main import app
from backend.tutor.quiz_session import _lookup

pytestmark = pytest.mark.prereqai
PDF = "backend/prereqai_eval/benchmark/pdfs/mixtral.pdf"
BASE = ("Linear Algebra", "Attention", "Transformer", "Softmax")


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "sessions"))
    monkeypatch.delenv("PREREQAI_PROFILE_DIR", raising=False)
    monkeypatch.setattr(mastery_model, "RAPID_GUESS_SECONDS", 0)
    return TestClient(app, base_url="http://localhost")


def _fail(client, session, concept):
    for _ in range(3):
        question = client.get(f"/api/session/{session}/diagnostic/question", params={"concept": concept}).json()
        right = _lookup(question["question_id"])[2]["answer"]
        wrong = next(i for i, option in enumerate(question["options"]) if option != right)
        client.post(f"/api/session/{session}/diagnostic/answer", json={"question_id": question["question_id"], "choice": wrong, "confidence": "high"})


@pytest.fixture
def session(client):
    with open(PDF, "rb") as handle:
        found = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}, data={"known": "Neural Networks"}).json()["session_id"]
    _fail(client, found, "Neural Networks")
    adjustments = client.get(f"/api/session/{found}/adaptive-plan").json()["adjustments"]
    assert ("Neural Networks", "reinstate") in {(a["concept"], a["action"]) for a in adjustments}
    return found


def _mark(client, session, concept, studied=True):
    return client.request("POST" if studied else "DELETE", f"/api/prerequisites/sessions/{session}/studied", params={"concept": concept})


def _view(client, session):
    return client.get(f"/api/session/{session}").json()


def _ticks(client, session):
    ticked, total = re.search(r"^(\d+) of (\d+) studied", client.get(f"/api/session/{session}/plan").text, re.MULTILINE).groups()
    return int(ticked), int(total)


def test_the_progress_list_has_the_reinstated_step_and_agrees_with_the_plan_file(client, session):
    view = _view(client, session)
    assert [item["concept"] for item in view["study_progress"]].count("Neural Networks") == 1 and len(view["study_progress"]) == 8
    assert _ticks(client, session) == (0, 8)
    assert view["readiness"]["total_concepts"] == 8 and view["readiness"]["ready_to_read"] is False


def test_the_paper_is_not_ready_while_the_reinstated_step_is_unstudied(client, session):
    for concept in BASE:
        assert _mark(client, session, concept).status_code == 200
    view = _view(client, session)
    assert view["readiness"]["ready_to_read"] is False and view["readiness"]["status"] == "Preparation Required"
    # Linear Algebra, studied, is planned again too: the struggling subject needs it (the root-cause rule), so 3 of the 5 steps are done, in the page and the plan file alike
    assert _ticks(client, session) == (view["readiness"]["completed_concepts"], view["readiness"]["total_concepts"]) == (3, 8)
    assert sum(item["completed"] for item in view["study_progress"]) == 3
    assert view["study_time"]["remaining_hours"] > 15


def test_the_reinstated_step_can_be_marked_studied_and_then_the_paper_is_ready(client, session):
    response = _mark(client, session, "neural networks")  # matched case-insensitively, like the plan's own steps
    assert response.status_code == 200
    for concept in [*BASE, *[step["concept"] for step in client.get(f"/api/session/{session}").json()["study_time"]["step_hours"] if step["concept"].startswith("Math: ")]]:  # the paper's mathematics steps count in readiness too (25 Dec 2026)
        _mark(client, session, concept)
    view = _view(client, session)
    assert view["readiness"]["ready_to_read"] is True and view["readiness"]["status"] == "Ready to Read"
    assert all(item["completed"] for item in view["study_progress"])
    assert not any(a["action"] == "reinstate" for a in client.get(f"/api/session/{session}/adaptive-plan").json()["adjustments"])


def test_unmarking_the_reinstated_step_plans_it_again(client, session):
    hours = _view(client, session)["study_time"]["remaining_hours"]
    assert _mark(client, session, "Neural Networks").status_code == 200
    assert _view(client, session)["study_time"]["remaining_hours"] == round(hours - 15, 2)
    assert _mark(client, session, "Neural Networks", studied=False).status_code == 200
    view = _view(client, session)
    assert view["study_time"]["remaining_hours"] == hours
    assert {item["concept"]: item["completed"] for item in view["study_progress"]}["Neural Networks"] is False
    assert view["readiness"]["ready_to_read"] is False


def test_an_unknown_concept_is_still_refused(client, session):
    response = _mark(client, session, "Quantum Chromodynamics")
    assert response.status_code == 422 and "Neural Networks" in response.text


def test_a_known_subject_that_was_not_failed_stays_out_of_the_plan(client):
    with open(PDF, "rb") as handle:
        found = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}, data={"known": "Neural Networks"}).json()["session_id"]
    assert _mark(client, found, "Neural Networks").status_code == 422
    view = _view(client, found)
    assert "Neural Networks" not in [item["concept"] for item in view["study_progress"]]
    for concept in [*BASE, *[step["concept"] for step in client.get(f"/api/session/{found}").json()["study_time"]["step_hours"] if step["concept"].startswith("Math: ")]]:  # the paper's mathematics steps count in readiness too (25 Dec 2026)
        _mark(client, found, concept)
    assert _view(client, found)["readiness"]["ready_to_read"] is True
