"""The mathematics steps are study steps everywhere (audit 29 Dec 2026): study_progress lists them and agrees with readiness, plan.md ticks them and a re-imported plan keeps
the ticks, the analyze `studied` field accepts them, and an old plan that ticks only concepts still imports."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.study_plan_markdown import studied_from_plan

pytestmark = pytest.mark.prereqai
PDF = "backend/prereqai_eval/benchmark/pdfs/mixtral.pdf"


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "sessions"))
    monkeypatch.delenv("PREREQAI_PROFILE_DIR", raising=False)
    return TestClient(app, base_url="http://localhost")


def _analyse(client, plan=None, **data):
    with open(PDF, "rb") as handle:
        files = {"paper": ("p.pdf", handle, "application/pdf")}
        if plan is not None:
            files["resume"] = ("plan.md", plan.encode(), "text/markdown")
        return client.post("/api/prerequisites/analyze", files=files, data=data).json()


def _maths(view):
    return [item["concept"] for item in view["study_progress"] if item["concept"].startswith("Math: ")]


def test_progress_lists_the_maths_steps_and_agrees_with_readiness(client):
    session = _analyse(client)["session_id"]
    view = client.get(f"/api/session/{session}").json()
    assert _maths(view) and view["readiness"]["total_concepts"] == len(view["study_progress"])


def test_marking_a_maths_step_is_kept_by_a_saved_plan(client):
    session = _analyse(client)["session_id"]
    step = _maths(client.get(f"/api/session/{session}").json())[0]
    assert client.post(f"/api/prerequisites/sessions/{session}/studied", params={"concept": step}).status_code == 200
    plan = client.get(f"/api/session/{session}/plan").text
    assert step in studied_from_plan(plan) and f"- [x] {step} (~" in plan
    again = _analyse(client, plan=plan)
    view = client.get(f"/api/session/{again['session_id']}").json()
    assert [item["concept"] for item in view["study_progress"] if item["completed"]] == [step]
    assert client.delete(f"/api/prerequisites/sessions/{session}/studied", params={"concept": step}).status_code == 200
    assert step in _maths(client.get(f"/api/session/{session}").json())  # unmarked, it is still a step of the plan


def test_the_studied_field_accepts_maths_steps_and_warns_on_unknown_ones(client):
    step = _maths(client.get(f"/api/session/{_analyse(client)['session_id']}").json())[0]
    outcome = _analyse(client, studied=f"{step},Math: Not A Real Skill")
    view = client.get(f"/api/session/{outcome['session_id']}").json()
    assert [item["concept"] for item in view["study_progress"] if item["completed"]] == [step]
    assert any("Math: Not A Real Skill" in warning for warning in outcome["warnings"]) and not any(step in warning for warning in outcome["warnings"])


def test_an_old_plan_with_only_concept_ticks_still_imports(client):
    session = _analyse(client)["session_id"]
    concept = next(item["concept"] for item in client.get(f"/api/session/{session}").json()["study_progress"] if not item["concept"].startswith("Math: "))
    plan = client.get(f"/api/session/{session}/plan").text
    old = "\n".join(line for line in plan.splitlines() if not line.startswith("- [ ] Math: ")).replace(f"[ ] 1. {concept}", f"[x] 1. {concept}")
    view = client.get(f"/api/session/{_analyse(client, plan=old)['session_id']}").json()
    assert concept in [item["concept"] for item in view["study_progress"] if item["completed"]] and _maths(view)
