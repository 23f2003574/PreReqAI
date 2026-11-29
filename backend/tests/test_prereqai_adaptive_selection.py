import pytest

from backend.prereqai_eval import selection_sim as sim
from backend.tutor import quiz_session
from backend.tutor.quiz_session import ASKABLE, question_id

pytestmark = pytest.mark.prereqai


def _answer(session, identifier, correct, day, confidence="medium"):
    session.quiz_pending.pop(identifier, None)
    session.quiz_attempts.append({"question_id": identifier, "concept": identifier.rpartition(":")[0], "outcome": "knew" if correct else "missed", "graded": True, "correct": correct,
                                  "confidence": confidence, "at": f"2026-11-{1 + day:02d}T09:00:00Z"})


def test_the_first_question_probes_a_foundation_before_the_concepts_that_build_on_it():
    session = sim._session()
    first = quiz_session.next_question(session)["concept"]
    needs = quiz_session._needs_first(sim.CONCEPTS)
    assert not needs[first] or not any(n in sim.CONCEPTS for n in needs[first]), first  # nothing it builds on is waiting among the candidates


def test_prerequisites_are_probed_before_their_dependents_in_every_run():
    for seed in range(40):
        session, needs, seen = sim._session(seed), quiz_session._needs_first(sim.CONCEPTS), set()
        for day in range(14):
            concept = quiz_session.next_question(session)["concept"]
            for need in needs[concept]:
                assert need in seen or not any(question_id(need, n) not in {a["question_id"] for a in session.quiz_attempts} for n in range(1, 4)), (seed, concept, need)
            seen.add(concept)
            _answer(session, quiz_session.next_question(session)["question_id"], day % 3 != 0, day)


def test_no_question_repeats_while_an_unasked_one_of_an_undecided_concept_remains():
    result = sim.evaluate(learners=60)
    assert result["repeats"] == 0


def test_a_mastered_concept_is_not_asked_again_while_others_are_undecided():
    session = sim._session()
    for day in range(7):  # six right answers on one concept, on different days: mastered
        _answer(session, question_id("Softmax", day % 3 + 1), True, day, "high")
    assert quiz_session._estimate(session, "Softmax")["mastered"]
    for _ in range(6):
        assert quiz_session.next_question(session)["concept"] != "Softmax"


def test_a_dependent_of_a_clearly_unknown_prerequisite_is_not_probed_yet():
    session = sim._session()
    for day in range(6):
        _answer(session, question_id("Large Language Model", day % 3 + 1), False, day)
    assert quiz_session._settled(quiz_session._estimate(session, "Large Language Model"))
    assert quiz_session.next_question(session)["concept"] != "Chain-of-Thought"


def test_the_difficulty_follows_what_is_known():
    assert quiz_session._wanted_level(None) == "Medium"
    assert quiz_session._wanted_level({"p": 0.2}) == "Easy" and quiz_session._wanted_level({"p": 0.9}) == "Hard" and quiz_session._wanted_level({"p": 0.5}) == "Medium"


def test_selection_is_deterministic_and_a_seed_breaks_ties_reproducibly():
    first = [quiz_session.next_question(sim._session(7))["question_id"] for _ in range(2)]
    assert first[0] == first[1]
    assert quiz_session.next_question(sim._session())["question_id"] == quiz_session.next_question(sim._session())["question_id"]


def test_naming_a_concept_still_serves_its_least_practised_question():
    session = sim._session()
    _answer(session, question_id("Softmax", 1), True, 0)
    assert quiz_session.next_question(session, "Softmax")["question_id"] != question_id("Softmax", 1)
    assert len(ASKABLE["Softmax"]) >= 3


def test_the_new_policy_needs_at_least_a_quarter_fewer_answers_than_the_old_one_and_decides_correctly():
    result = sim.evaluate(learners=200)
    assert result["reduction"] >= 0.25, result
    assert result["wrong_decisions"] <= 0.01 * 200 * len(sim.CONCEPTS), result
