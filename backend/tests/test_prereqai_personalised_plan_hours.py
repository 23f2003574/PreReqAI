"""The learner's personal plan states the planner's own hours for every subject, also those outside the curated table, so its workload is the plan's workload."""
import json

import pytest

from backend import adaptive_plan, cli
from backend.platform.prereqai_platform import PreReqAIPlatform
from backend.prerequisites.personalised_plan import build_plan
from backend.prerequisites.prerequisite_learning_planner import PrerequisiteLearningPlanner as Planner
from backend.session import session_manager

pytestmark = pytest.mark.prereqai
PDFS = "backend/prereqai_eval/benchmark/pdfs/"
KNOWN = {"dpo": [], "mixtral": ["Linear Algebra"], "chain-of-thought": ["Neural Networks"]}


@pytest.fixture(scope="module")
def analysed():
    found = {}
    for name, known in KNOWN.items():
        platform = PreReqAIPlatform()
        body = platform.analyze(f"{PDFS}{name}.pdf", known=known)
        found[name] = {"paper": session_manager.get(body["session_id"]).paper, "report": body["report"]}
        session_manager.delete(body["session_id"])
    return found


@pytest.mark.parametrize("name", list(KNOWN))
def test_the_workload_is_the_plans_own(analysed, name):
    paper, report = analysed[name]["paper"], analysed[name]["report"]
    plan = build_plan(paper)
    steps = {s["concept"]: s for s in report["learning_plan"]}
    assert {o["concept"]: (o["estimated_hours"], o["hours_source"]) for o in plan["outstanding"]} == {c: (s["estimated_hours"], s["hours_source"]) for c, s in steps.items()}
    maths = sum(s["estimated_hours"] for s in report["math_plan"])  # the workload counts the mathematics steps too, as the calendar does (23 Dec 2026)
    assert plan["workload"]["remaining_hours"] == round(sum(s["estimated_hours"] for s in steps.values()) + maths, 2) == report["study_time"]["remaining_hours"]
    assert any(c not in Planner.STUDY_TIME for c in steps), "the paper needs a subject outside the curated table for this test to say anything"


def test_known_subjects_and_the_newcomers_total_use_the_same_hours(analysed):
    work = build_plan(analysed["mixtral"]["paper"])["workload"]
    assert work["known_hours"] == Planner.STUDY_TIME["Linear Algebra"] and work["without_your_knowledge_hours"] == work["known_hours"] + work["remaining_hours"]


def test_a_known_subject_outside_the_curated_table_is_planned_again_with_the_planners_hours():
    outside = next(n for n in Planner._needs() if n not in Planner.STUDY_TIME)
    assert adaptive_plan._known_hours(outside) == Planner._hours_and_source(outside, Planner._needs())[0] > 0


def test_the_command_line_shows_that_workload(tmp_path, capsys):
    arguments = ["prerequisites", "analyze", f"{PDFS}mixtral.pdf", "--profile", str(tmp_path / "me.json")]
    assert cli.main([*arguments, "--json"]) == 0
    report = json.loads(capsys.readouterr().out)["report"]
    assert cli.main(arguments) == 0
    assert f"{report['study_time']['remaining_hours']}h left of" in capsys.readouterr().out
