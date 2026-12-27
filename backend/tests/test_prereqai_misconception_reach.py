"""Every misconception record is offered as an option by some question of its concept, so a learner who picks it is diagnosed."""
import pytest

from backend.prereqai_eval import misconception_reach
from backend.tutor import diagnostic, misconceptions, quiz_session

pytestmark = pytest.mark.prereqai


def test_every_record_is_reachable_and_the_report_counts_them():
    report = misconception_reach.evaluate()
    assert report["records"] == len(misconceptions.RECORDS) == 245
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
    assert report["unreachable"] == ["x-orphan"] and report["share"] < 1.0 and report["records"] == 246


def test_no_concept_question_offers_another_questions_true_answer_as_a_wrong_option_and_options_are_deterministic():
    from backend.prereqai_eval import misconception_reach

    report = misconception_reach.distractor_validity()
    assert report["questions"] > 300 and report["borrowed_true"] == 0 and report["nondeterministic"] == 0  # was 375 of 375 questions borrowing a keyed answer
    assert report["without_misconception"] <= 28  # concepts with no record of their own: false statements of other concepts fill in, none is a diagnostic record
    assert misconception_reach.evaluate()["share"] == 1.0  # every record is still reachable


# The wrong option a concept's own records cannot fill came from any concept sharing a prerequisite (72 such "siblings" for Transformer), in length order: 275 of 426 such options shared no content term with the
# question and 337 of 1,125 wrong options named a concept the question does not. They are now ranked by relationship and topic (see diagnostic._foreign_ranked).
def test_wrong_options_stay_on_the_questions_topic():
    report = misconception_reach.distractor_relevance()
    assert report["questions"] == 403 and report["wrong_options"] == 1209
    assert report["foreign"] == report["foreign_floor"] == 456  # 438 since the 10 Medium questions of 23 Dec 2026, 456 since the 18 survival-analysis questions of 27 Dec 2026; each concept has 2 records (9 have none) for 3 questions of 3 wrong options: no selection can need fewer foreign options
    assert report["foreign_topical"] >= 420  # was 151
    assert report["names_other_concept"] <= 150  # was 337
    assert report["topical_share"] >= 0.97  # was 0.737


def test_foreign_candidates_rank_direct_neighbours_on_the_topic_first():
    concept = "Transformer"
    _, _, item = quiz_session._lookup(diagnostic.question_id(concept, 1))
    from backend.prerequisites.prerequisite_detector import PrerequisiteDetector
    from backend.tutor.misconception_registry import COMMON_MISCONCEPTIONS

    rules = PrerequisiteDetector.PREREQUISITE_RULES
    direct = set(rules.get(concept, ())) | {name for name, needs in rules.items() if concept in needs}
    texts = [t for name, records in COMMON_MISCONCEPTIONS.items() if name != concept for t in records]
    ranked = diagnostic._foreign_ranked(concept, item, texts)
    origin = {t: name for name, records in COMMON_MISCONCEPTIONS.items() for t in records}
    assert ranked and origin[ranked[0][0]] in direct and ranked[0][1]
    first_far = next(i for i, (_, close) in enumerate(ranked) if not close)
    assert all(close for _, close in ranked[:first_far]) and not any(close for _, close in ranked[first_far:])  # the related tier comes first, as one block
    assert len(ranked) == len(set(texts))


def test_an_unrelated_concept_sharing_a_prerequisite_is_not_a_related_distractor_by_that_alone():
    concept = "Transformer"
    _, _, item = quiz_session._lookup(diagnostic.question_id(concept, 1))
    from backend.tutor.misconception_registry import COMMON_MISCONCEPTIONS

    siblings = set(diagnostic._siblings(concept))
    related, unrelated, correct = diagnostic.distractor_pool(diagnostic.question_id(concept, 1))
    topic = diagnostic._topic(f"{concept} {item['question']} {item['answer']}")
    origin = {t: name for name, records in COMMON_MISCONCEPTIONS.items() for t in records}
    off_topic_siblings = [t for t in related if origin.get(t) in siblings and origin.get(t) != concept and not topic & diagnostic._topic(t)]
    from backend.prerequisites.prerequisite_detector import PrerequisiteDetector

    rules = PrerequisiteDetector.PREREQUISITE_RULES
    direct = set(rules.get(concept, ())) | {name for name, needs in rules.items() if concept in needs}
    assert all(origin.get(t) in direct for t in off_topic_siblings)  # only a direct neighbour stays related without a shared term
    assert correct not in related and correct not in unrelated


def test_the_options_never_include_a_valid_answer_and_are_deterministic_for_every_question():
    keyed = {" ".join(q["answer"].lower().split()) for items in diagnostic.ASKABLE.values() for q in items}
    for concept, items in diagnostic.ASKABLE.items():
        if concept.startswith("Math: "):
            continue
        for number, item in enumerate(items, start=1):
            identifier = diagnostic.question_id(concept, number)
            options = diagnostic.options_for(identifier)
            assert options == diagnostic.options_for(identifier) and len(set(options)) == 4 and item["answer"] in options
            assert not any(" ".join(o.lower().split()) in keyed for o in options if o != item["answer"])
