"""The page and the tutor say what is true (28 Dec 2026): whether analyses are kept, that scans need Tesseract, one figure for the hours left, no internal field names, and the analysis form before "My data"."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.pipeline import ResearchPaperPipeline
from backend.prereqai_eval.negative_controls import _pdf
from backend.tutor.rule_based_tutor import RuleBasedTutor

pytestmark = pytest.mark.prereqai
ROOT = Path(__file__).resolve().parents[2]
PAGE = (ROOT / "backend/web/index.html").read_text(encoding="utf-8")


@pytest.mark.parametrize("directory", [False, True])
def test_the_session_list_says_whether_analyses_outlive_the_server(tmp_path, monkeypatch, directory):
    monkeypatch.delenv("PREREQAI_SESSION_DIR", raising=False)
    if directory:
        monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "sessions"))
    assert TestClient(app, base_url="http://localhost").get("/api/session").json()["saved"] is directory


def test_the_page_makes_no_unconditional_promise_to_save_and_names_the_readme_section():
    assert "is saved on this computer's PreReqAI server" not in PAGE and "scans are not read" not in PAGE
    assert "keptNote(body.saved)" in PAGE and "'Keep your analyses' in the README" in PAGE
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "Keep your analyses" in readme and "PREREQAI_SESSION_DIR" in readme and "PREREQAI_PROFILE_DIR" in readme


def test_the_analysis_form_comes_before_my_data():
    assert PAGE.index('id="form"') < PAGE.index('id="results"') < PAGE.index('id="mydata"') and PAGE.count('id="mydata"') == 1


def test_the_overview_counts_the_mathematics_steps_the_plan_counts(monkeypatch):
    from backend import math_plan

    path = _pdf(["A Small Study of Dropout", "Abstract", "We train a neural network with dropout and gradient descent.", "1 Introduction", "Dropout reduces overfitting. Dropout is used in each layer.", "2 Method", "We apply dropout and gradient descent."])
    paper = ResearchPaperPipeline().run(path).paper
    plan = sum(step.estimated_hours for step in paper.learning_plan)
    assert plan
    monkeypatch.setattr(math_plan, "paper_steps", lambda _paper: [{"concept": "Math: Logarithms", "estimated_hours": 1.5}, {"concept": "Math: Sums", "estimated_hours": 1.2}])
    assert f"Preparation left: about {plan + 2.7:g} hours, 2.7 of them on the mathematics its equations use." in RuleBasedTutor._overview_answer(paper, "Summarize this paper")
    monkeypatch.setattr(math_plan, "paper_steps", lambda _paper: [])
    assert f"Preparation left: about {plan:g} hours." in RuleBasedTutor._overview_answer(paper, "Summarize this paper")


def test_no_answer_shows_internal_field_names():
    assert "supporting_concepts and" not in (ROOT / "backend/api/session_routes.py").read_text(encoding="utf-8")


def test_a_finished_round_of_self_marked_answers_shows_no_percentage():
    assert "Math.round(entry.mastery * 100)" not in PAGE and "el(\"p\", overallNote(entry))" in PAGE
    note = PAGE[PAGE.index("function overallNote(entry)"):PAGE.index("function renderRound()")]
    assert note.index("!entry.graded_attempts") < note.index("no mastery estimate yet") < note.index("Math.round(entry.p_mastery * 100)")
