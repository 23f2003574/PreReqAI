"""Equation questions have exactly one right option (17 Dec audit task 6): the answer is the equation's first detected subject and no distractor is a subject the equation also
matches, so a learner who names another subject the notation really uses is never marked wrong. Items keep evidence class "recognition"."""
import glob
import re

import pytest

from backend.parsing.math_subtopics import subtopics_of
from backend.platform import platform
from backend.session import session_manager
from backend.tutor import paper_quiz

pytestmark = pytest.mark.prereqai
PDFS = sorted(glob.glob("backend/prereqai_eval/*/pdfs/*.pdf")) + ["examples/prerequisites/sample-paper.pdf"]


@pytest.fixture(scope="module")
def sessions(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
        yield {path: platform.analyze(path)["session_id"] for path in PDFS}


def test_no_equation_item_on_any_bundled_paper_offers_a_second_right_answer(sessions):
    total = 0
    for path, sid in sessions.items():
        session = session_manager.get(sid)
        equations = {f"equation~{e.equation_id}:1": e for e in session.paper.equations}
        for q in paper_quiz.build_comprehension(session):
            if q["kind"] != "equation":
                continue
            total += 1
            subjects = [s for _, s, _, _ in subtopics_of(equations[q["question_id"]].expression) if s in paper_quiz.MATH_SUBJECTS]
            options = re.search(r"read it: (.*)\?$", q["prompt"]).group(1).split(", ")
            assert q["answer"] == subjects[0], (path, q["question_id"], subjects)
            assert len(options) == 4 and q["answer"] in options and not set(options) - {q["answer"]} & set(subjects), (path, q["question_id"], options, subjects)
            assert paper_quiz.evidence_class(q) == "recognition"
            assert [paper_quiz.check(q, o) for o in options].count(True) == 1
    assert total >= 3  # the bundled papers still yield equation questions


class _Equation:
    def __init__(self, equation_id, expression):
        self.equation_id, self.expression, self.page_number, self.tag, self.section, self.rendered = equation_id, expression, 2, None, "Method", ""


def test_an_equation_using_too_many_subjects_is_skipped_and_subjects_are_not_forced_apart(monkeypatch):
    from backend.parsing import equation_structure

    monkeypatch.setattr(equation_structure, "is_reliable", lambda equation: True)
    session = type("S", (), {})()
    session.paper = type("P", (), {})()
    one = "p(y | x) = exp(r(x, y)) / Z(x)"
    session.paper.equations = [_Equation("e1", one), _Equation("e2", one)]
    made = paper_quiz._equations(session)
    first = [s for _, s, _, _ in subtopics_of(one) if s in paper_quiz.MATH_SUBJECTS][0]
    assert [q["answer"] for q in made] == [first, first]  # the same primary subject twice, never a secondary one to keep answers distinct
    busy = _Equation("e3", one)
    monkeypatch.setattr(paper_quiz, "MATH_SUBJECTS", tuple({s for _, s, _, _ in subtopics_of(one)}) + ("Optimization",))
    session.paper.equations = [busy]
    assert paper_quiz._equations(session) == []  # fewer than three subjects the equation does not use: no item
