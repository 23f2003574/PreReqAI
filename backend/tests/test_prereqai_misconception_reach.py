"""Every misconception record is offered as an option by some question of its concept, so a learner who picks it is diagnosed."""
import pytest

from backend.prereqai_eval import misconception_reach
from backend.tutor import diagnostic, misconceptions, quiz_session

pytestmark = pytest.mark.prereqai


def test_every_record_is_reachable_and_the_report_counts_them():
    report = misconception_reach.evaluate()
    assert report["records"] == len(misconceptions.RECORDS) == 233
    assert report["reachable"] == report["records"] and report["unreachable"] == [] and report["concepts_without_reachable"] == []


def test_the_records_of_a_concept_are_dealt_round_robin_to_its_questions():
    for concept, rows in misconceptions.BY_CONCEPT.items():
        questions = len(diagnostic.ASKABLE[concept])
        offered = [diagnostic.linked_misconceptions(concept, n) for n in range(1, questions + 1)]
        assert all(len(o) == 1 for o in offered)
        assert {o[0] for o in offered} == {r["text"] for r in rows[:questions]}  # distinct records for distinct questions while records last


def test_the_linked_record_is_an_option_of_its_question_without_duplicating_distractors():
    for concept in list(misconceptions.BY_CONCEPT)[:40]:
        for number in (1, 2, 3):
            options = diagnostic.options_for(diagnostic.question_id(concept, number))
            assert len(options) == len(set(options)) == 4
            assert diagnostic.linked_misconceptions(concept, number)[0] in options


def test_picking_a_linked_option_is_diagnosed_as_that_record_through_the_grading_path():
    concept = "Softmax"
    for number in (1, 2, 3):
        identifier = diagnostic.question_id(concept, number)
        text = diagnostic.linked_misconceptions(concept, number)[0]
        record = misconceptions.identify(concept, text)
        assert record and record["reviewed"] is False  # AI-written, not reviewed
        _, _, item = quiz_session._lookup(identifier)
        assert text != item["answer"] and text in diagnostic.options_for(identifier)


def test_a_record_no_option_carries_is_reported_unreachable_and_the_share_falls(monkeypatch):
    orphan = {"id": "x-orphan", "concept": "Softmax", "text": "A statement that no question of the bank offers as an option.", "remediation": "n/a", "reviewed": False}
    monkeypatch.setattr(misconceptions, "RECORDS", [*misconceptions.RECORDS, orphan])
    report = misconception_reach.evaluate()
    assert report["unreachable"] == ["x-orphan"] and report["share"] < 1.0 and report["records"] == 234


def test_no_concept_question_offers_another_questions_true_answer_as_a_wrong_option_and_options_are_deterministic():
    from backend.prereqai_eval import misconception_reach

    report = misconception_reach.distractor_validity()
    assert report["questions"] > 300 and report["borrowed_true"] == 0 and report["nondeterministic"] == 0  # was 375 of 375 questions borrowing a keyed answer
    assert report["without_misconception"] <= 27  # concepts with no record of their own: false statements of other concepts fill in, none is a diagnostic record
    assert misconception_reach.evaluate()["share"] == 1.0  # every record is still reachable
