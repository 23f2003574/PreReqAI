"""Stored or imported equation~ and order~ answers never count as concept mastery (17 Dec audit task 13): new ones were already kept out (9e98c5e), but entries recorded before that
or arriving by import still made mastery rows and adaptive-plan evidence. They stay in the profile, its history and its export."""
import pytest

from backend import adaptive_plan, learner_profile, spaced_review
from backend.tests.test_prereqai_imported_evidence import _document, _entry, _import, _quiz, server  # noqa: F401  (the shared server fixture)

pytestmark = pytest.mark.prereqai
NOW = spaced_review.parse_time("2026-11-21T10:00:00Z")


def test_equation_or_ordering_entries_alone_give_no_mastery_trajectory_confusion_or_plan_evidence():
    for quiz in ({"equation~3:1": _entry("Calculus"), "equation~7:1": _entry("Calculus")}, {"order~para-4-0:1": _entry("Reading practice"), "order~para-9-1:1": _entry("Attention")}):
        assert learner_profile.mastery(quiz, NOW) == []
        assert learner_profile.mastery_trajectory(quiz) == [] and learner_profile.confusion_pairs(quiz) == []
        assert adaptive_plan.profile_evidence(quiz, NOW) == {} and adaptive_plan.lapsed_evidence(quiz, NOW) == {} and learner_profile.mastered(quiz, NOW) == {}


def test_other_entries_are_rated_exactly_as_without_the_recognition_entries():
    concept = {"Softmax:1": _entry("Softmax"), "Softmax:2": _entry("Softmax"), "claim~p-abc123:1": _entry("Attention"), "Attention:1": _entry("Attention")}
    mixed = {**concept, "equation~3:1": _entry("Softmax"), "order~para-4-0:1": _entry("Attention"), "equation~4:1": _entry("Calculus")}
    assert learner_profile.mastery(mixed, NOW) == learner_profile.mastery(concept, NOW) != []
    assert adaptive_plan.profile_evidence(mixed, NOW) == adaptive_plan.profile_evidence(concept, NOW) and "Softmax" in adaptive_plan.profile_evidence(concept, NOW)
    assert learner_profile.mastery_trajectory(mixed) == learner_profile.mastery_trajectory(concept)
    assert set(learner_profile.concept_evidence(mixed)) == set(concept)  # claim~ and bank questions stay concept evidence


def test_an_imported_profile_keeps_its_recognition_history_but_not_as_mastery(server):  # noqa: F811
    document = _document(**{"equation~3:1": _entry("Calculus"), "order~para-4-0:1": _entry("Reading practice")})
    assert _import(server, document).status_code == 200
    stored = _quiz(server)
    assert set(stored) == {"equation~3:1", "order~para-4-0:1"} and stored["equation~3:1"]["graded_history"] == document["quiz"]["equation~3:1"]["graded_history"]  # history and export keep them
    body = server.get("/api/profiles/me", headers={"Authorization": "Bearer alice-token-123456"}).json()
    assert body["mastery"] == [] and body["confusions"] == []
    assert server.get("/api/profiles/me/trajectory", headers={"Authorization": "Bearer alice-token-123456"}).json()["concepts"] == []
