"""The hours in the difficulty explanation are the study plan's hours. Before 14 Dec 2026 they came from a different table (a 5-hour fallback for LLM, Softmax, RL and SFT), so DPO read
'about 64 hours' beside a 67-hour plan, Mixtral 50 beside 47 and Constitutional AI 66 beside 71."""
import re

import pytest

from backend.models.paper import Paper
from backend.prerequisites.difficulty_assessment_engine import DifficultyAssessmentEngine, prerequisite_effort
from backend.prerequisites.prerequisite_learning_planner import PrerequisiteLearningPlanner

pytestmark = pytest.mark.prereqai


def _paper(concepts):
    from backend.models.paper import MissingPrerequisite

    paper = Paper.__new__(Paper)
    paper.concepts, paper.prerequisites, paper.learning_plan = [], [], []
    paper.missing_prerequisites = [MissingPrerequisite(concept=c, satisfied=False, reason="") for c in concepts]
    return paper


@pytest.mark.parametrize("concepts", [["Large Language Model", "Softmax"], ["Reinforcement Learning", "Supervised Fine-Tuning", "Neural Networks"], ["Probability", "Large Language Model"]])
def test_the_difficulty_hours_equal_the_plan_hours(concepts):
    paper = _paper(concepts)
    PrerequisiteLearningPlanner().generate(paper)
    planned = sum(step.estimated_hours for step in paper.learning_plan)
    assert sum(entry[1] for entry in prerequisite_effort(paper)) == planned
    DifficultyAssessmentEngine().assess(paper)
    assert re.search(rf"about {planned:g} hours", paper.difficulty.explanation)
