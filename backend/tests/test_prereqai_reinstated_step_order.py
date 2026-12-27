"""Subjects planned again are laid out foundations first: after what they build on and before what builds on them, in the proposal, in the adapted plan and on the calendar."""
from datetime import date
import re

import pytest
from fastapi.testclient import TestClient

from backend import adaptive_plan, mastery_model, study_calendar
from backend.main import app
from backend.prerequisites.prerequisite_learning_planner import PrerequisiteLearningPlanner
from backend.prerequisites.prerequisite_paths import KNOWN_REASON
from backend.tutor.quiz_session import _lookup

pytestmark = pytest.mark.prereqai
GRAPH = PrerequisiteLearningPlanner._needs()


def report(steps, known, importance=None):
    return {"learning_plan": [{"concept": name, "estimated_hours": 4.0} for name in steps], "math_plan": [{"concept": "Math: Entropy", "estimated_hours": 2.0}],
            "missing_prerequisites": [{"concept": n, "importance": importance} for n in steps] + [{"concept": n, "importance": None, "reason": KNOWN_REASON} for n in known], "study_progress": []}


def misses(*concepts):
    return [{"graded": True, "concept": c, "correct": False, "confidence": "high", "question_id": f"{c}:{i}"} for c in concepts for i in (1, 2, 3)]


def orders(paper, attempts, overrides=None):
    """The concept order in the proposal, in the adapted plan and on the calendar."""
    proposal = [item["concept"] for item in adaptive_plan.propose(paper, attempts, overrides)["plan"]]
    adapted = adaptive_plan.adapted_report(paper, attempts, overrides)
    steps, importance, _ = study_calendar.plan_inputs(adapted)
    days = study_calendar.build_calendar(steps, importance, 3.0, date(2026, 12, 22))["days"]
    return proposal, [step.concept for step in steps], list(dict.fromkeys(item["concept"] for day in days for item in day["items"]))


def assert_foundations_first(names):
    for concept in names:
        early = [need for need in PrerequisiteLearningPlanner._closure(concept, GRAPH) if need in names and names.index(need) > names.index(concept)]
        assert not early, f"{concept} before {early} in {names}"


CASES = [
    (["Neural Networks", "Attention"], ["Linear Algebra", "Calculus", "Optimization", "Probability"], ["Neural Networks"]),  # several root causes at once
    (["Neural Networks", "Attention"], ["Optimization", "Calculus", "Linear Algebra"], ["Neural Networks", "Attention"]),
    (["Probability", "Attention"], ["Linear Algebra"], ["Linear Algebra"]),  # called known and failed directly, needed by a planned step
    (["Statistics"], ["Neural Networks", "Linear Algebra", "Calculus"], ["Neural Networks"]),  # the failed subject and its own foundations, all called known
    (["Statistics"], ["Probability", "Neural Networks", "Calculus"], ["Neural Networks", "Calculus", "Statistics"]),
]


@pytest.mark.parametrize("importance", [None, "essential"])
@pytest.mark.parametrize("steps, known, failed", CASES)
def test_reinstated_steps_follow_the_prerequisite_graph_everywhere(steps, known, failed, importance):
    found = orders(report(steps, known, importance), misses(*failed))
    for names in found:
        assert_foundations_first(names)
        assert set(steps) | {"Math: Entropy"} < set(names)
    assert found[0] == found[1]  # the plan is scheduled from the order the learner is shown
    assert [n for n in found[0] if n in steps] == steps  # the plan's own steps keep their order


@pytest.mark.parametrize("known", [["Calculus", "Linear Algebra", "Optimization"], ["Optimization", "Linear Algebra", "Calculus"]])
def test_the_order_the_learner_listed_subjects_in_does_not_matter(known):
    names = orders(report(["Neural Networks"], known), misses("Neural Networks"))[0]
    assert names[-2:] == ["Neural Networks", "Math: Entropy"] and names.index("Calculus") < names.index("Neural Networks") and names.index("Linear Algebra") < names.index("Neural Networks")


def test_a_reinstated_subject_nothing_needs_goes_after_the_plans_subjects_and_before_the_mathematics():
    assert orders(report(["Statistics"], ["Graphs"]), misses("Graphs"))[0] == ["Statistics", "Graphs", "Math: Entropy"]


def test_the_listed_changes_follow_the_same_order():
    result = adaptive_plan.propose(report(["Statistics"], ["Neural Networks", "Linear Algebra", "Calculus"]), misses("Neural Networks"))
    listed = [a["concept"] for a in result["adjustments"] if a["action"] == "reinstate"]
    assert listed == [p["concept"] for p in result["plan"] if p.get("reinstated")] and listed[-1] == "Neural Networks"


def test_a_rejected_step_stays_listed_without_time_and_off_the_calendar():
    paper = report(["Neural Networks"], ["Calculus"])
    proposal, adapted, days = orders(paper, misses("Neural Networks"), {"Calculus": "reject"})
    assert proposal.index("Calculus") < proposal.index("Neural Networks") and "Calculus" not in adapted and "Calculus" not in days


# The same order in every list of a session (audit 27 Dec 2026): Neural Networks, planned again, was step 3 of the adapted plan but last in study_progress, and plan.md renumbered
# it from 3 to 5 once it was marked studied, while next_resources and the tutor listed it third.
_PDF = "backend/prereqai_eval/benchmark/pdfs/mixtral.pdf"
_ORDER = ["Linear Algebra", "Attention", "Neural Networks", "Transformer", "Softmax"]


@pytest.fixture
def api_client(monkeypatch, tmp_path):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "sessions"))
    monkeypatch.delenv("PREREQAI_PROFILE_DIR", raising=False)
    monkeypatch.setattr(mastery_model, "RAPID_GUESS_SECONDS", 0)
    return TestClient(app, base_url="http://localhost")


def _api_analyse(api_client, **data):
    with open(_PDF, "rb") as handle:
        return api_client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}, data=data).json()["session_id"]


def _api_fail(api_client, session, concept):
    for _ in range(3):
        question = api_client.get(f"/api/session/{session}/diagnostic/question", params={"concept": concept}).json()
        right = _lookup(question["question_id"])[2]["answer"]
        wrong = next(i for i, option in enumerate(question["options"]) if option != right)
        api_client.post(f"/api/session/{session}/diagnostic/answer", json={"question_id": question["question_id"], "choice": wrong, "confidence": "high"})


def _api_orders(api_client, session):
    view = api_client.get(f"/api/session/{session}").json()
    plan = re.findall(r"^- \[[ x]\] (\d+)\. (.+?) \(~", api_client.get(f"/api/session/{session}/plan").text, re.MULTILINE)
    answer = api_client.post(f"/api/session/{session}/question", json={"question": "What should I study before reading this paper?"}).json()["responses"][0]["answer"]
    told = sorted((answer.find(name), name) for name in _ORDER if name in answer)
    return [item["concept"] for item in view["study_progress"] if not item["concept"].startswith("Math: ")], [name for _, name in plan], dict((name, int(n)) for n, name in plan), [name for _, name in told], view["next_resources"]


def test_the_planned_again_step_has_one_place_before_and_after_studying(api_client):
    session = _api_analyse(api_client, known="Neural Networks")
    _api_fail(api_client, session, "Neural Networks")
    progress, plan, numbers, told, resources = _api_orders(api_client, session)
    assert progress == plan == told == _ORDER and [r["concept"] for r in resources] == _ORDER and numbers["Neural Networks"] == 3
    api_client.post(f"/api/prerequisites/sessions/{session}/studied", params={"concept": "Neural Networks"})
    progress, plan, numbers, _, resources = _api_orders(api_client, session)
    assert progress == plan == _ORDER and numbers["Neural Networks"] == 3
    assert [r["concept"] for r in resources] == [name for name in _ORDER if name != "Neural Networks"]
    api_client.delete(f"/api/prerequisites/sessions/{session}/studied", params={"concept": "Neural Networks"})
    assert _api_orders(api_client, session)[2]["Neural Networks"] == 3


def test_an_unadapted_plan_keeps_its_order(api_client):
    session = _api_analyse(api_client)
    progress, plan, numbers, _, _ = _api_orders(api_client, session)
    assert progress == plan and sorted(plan) == sorted(_ORDER) and list(numbers.values()) == [1, 2, 3, 4, 5]
