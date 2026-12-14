"""Misconception coverage: structured, AI-written (unreviewed) records for at least 40 concepts, found in the diagnostic's options, attributed to the learner's attempt and, when repeated, changing the plan."""
from datetime import timedelta
from types import SimpleNamespace

import pytest

from backend import adaptive_plan, spaced_review
from backend.tutor import diagnostic, misconceptions
from backend.tutor.misconception_registry import COMMON_MISCONCEPTIONS
from backend.tutor.quiz_session import ASKABLE, question_id

pytestmark = pytest.mark.prereqai


def test_at_least_forty_concepts_have_two_or_more_distinct_misconceptions():
    covered = {c: r for c, r in misconceptions.BY_CONCEPT.items() if len(r) >= 2}
    assert len(covered) >= 40 and set(covered) <= set(ASKABLE)
    assert all(len({misconceptions._norm(x["text"]) for x in rows}) == len(rows) for rows in covered.values())


def test_every_record_is_complete_unique_and_marked_unreviewed():
    ids = [r["id"] for r in misconceptions.RECORDS]
    assert len(ids) == len(set(ids)) and set(ids) == set(misconceptions.BY_ID)
    for r in misconceptions.RECORDS:
        assert r["text"].strip() and r["remediation"].strip() and r["id"].startswith(misconceptions._slug(r["concept"]))
        assert r["reviewed"] is False and "not human-reviewed" in r["provenance"]


def test_no_misconception_leaks_or_contains_a_correct_answer_of_its_concept():
    for concept, rows in misconceptions.BY_CONCEPT.items():
        answers = [misconceptions._norm(q["answer"]) for q in ASKABLE[concept]]
        for r in rows:
            text = misconceptions._norm(r["text"])
            assert all(text != a and text not in a and a not in text for a in answers), (r["id"], r["text"])


def test_the_four_original_misconceptions_keep_their_wording_and_the_registry_is_derived_from_the_records():
    assert COMMON_MISCONCEPTIONS["Softmax"][:2] == ["Softmax always chooses the correct class.", "Softmax is a loss function."]
    assert COMMON_MISCONCEPTIONS == {c: misconceptions.texts(c) for c in misconceptions.BY_CONCEPT}


def _session():
    return SimpleNamespace(quiz_attempts=[], quiz_pending={}, paper=SimpleNamespace(concepts=[]))


def _pick(session, identifier, text):
    served = diagnostic.order_for_attempt(identifier, 0)
    session.quiz_pending[identifier] = {"revealed": False, "options": list(served)}
    return diagnostic.grade(session, identifier, served.index(text), "high")


def _question_offering_a_misconception(concept):
    for number in range(1, len(ASKABLE[concept]) + 1):
        identifier = question_id(concept, number)
        for r in misconceptions.BY_CONCEPT[concept]:
            if r["text"] in diagnostic.options_for(identifier):
                return identifier, r
    raise AssertionError(concept)


def test_the_diagnostic_offers_a_misconception_as_a_distractor_for_the_covered_concepts():
    offered = sum(any(r["text"] in diagnostic.options_for(question_id(c, n)) for n in range(1, len(ASKABLE[c]) + 1) for r in rows) for c, rows in misconceptions.BY_CONCEPT.items())
    assert offered >= 40


def test_choosing_a_misconception_is_attributed_with_its_correction_and_provenance():
    session = _session()
    identifier, record = _question_offering_a_misconception("Softmax")
    verdict = _pick(session, identifier, record["text"])
    assert verdict["correct"] is False and verdict["misconception"]["id"] == record["id"]
    assert verdict["misconception"]["remediation"] == record["remediation"] and verdict["misconception"]["reviewed"] is False
    assert session.quiz_attempts[-1]["misconception"] == record["id"]


def test_a_wrong_answer_that_is_no_misconception_and_a_right_answer_are_not_attributed():
    session = _session()
    identifier = question_id("Softmax", 1)
    assert "misconception" not in _pick(session, identifier, ASKABLE["Softmax"][0]["answer"])
    assert "misconception" not in session.quiz_attempts[-1]


def _evidence_after(times):
    session = _session()
    identifier, record = _question_offering_a_misconception("Dropout")
    for _ in range(times):
        for attempt in session.quiz_attempts:  # the learner comes back to the question a day later: an answer given right after the answer was shown is practice, not evidence (diagnostic.answer_shown_recently)
            attempt["at"] = spaced_review.stamp(spaced_review.parse_time(attempt["at"]) - timedelta(hours=24))
        _pick(session, identifier, record["text"])
    return record, adaptive_plan.evidence_from_attempts(session.quiz_attempts)["Dropout"]


def test_the_same_misconception_twice_changes_the_plan_and_once_does_not():
    record, once = _evidence_after(1)
    assert adaptive_plan.repeated_misconceptions(once) == [] and "same wrong idea" not in adaptive_plan.decide("Dropout", 2.0, once)[2]
    record, twice = _evidence_after(2)
    action, factor, reason = adaptive_plan.decide("Dropout", 2.0, twice)
    assert action == "remediate" and factor == adaptive_plan.REMEDIATE_FACTOR and record["text"] in reason and "not human-reviewed" in reason


def test_the_correction_is_listed_first_in_the_remediation():
    record, twice = _evidence_after(2)
    items = adaptive_plan._remediation(twice["missed"], twice)
    assert items[0]["misconception_id"] == record["id"] and items[0]["times_chosen"] == 2 and items[0]["correction"] == record["remediation"] and items[0]["reviewed"] is False
    assert all("question_id" in i for i in items[1:])
