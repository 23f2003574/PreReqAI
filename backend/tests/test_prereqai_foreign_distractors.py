"""Wrong options taken from another concept's misconception records are told apart by how that concept relates to the question's: a curated prerequisite or dependent may be a real
confusion (recorded as confused_with, with that record's remediation); an unrelated concept's record is a plain false statement (no confusion, no misconception attributed, its correction
shown as such). Before 14 Dec 2026, 426 of 1,125 wrong options were foreign records and every pick recorded a confusion with no remediation. The records are AI-written and unreviewed."""
import time
from types import SimpleNamespace

import pytest

from backend.prerequisites.prerequisite_detector import PrerequisiteDetector
from backend.tutor import diagnostic, misconceptions
from backend.tutor.quiz_session import ASKABLE, question_id

pytestmark = pytest.mark.prereqai
RULES = PrerequisiteDetector.PREREQUISITE_RULES


def _wrong_options():
    for concept, items in ASKABLE.items():
        if concept.startswith("Math: ") or concept in diagnostic._math_names():
            continue
        for number, item in enumerate(items, 1):
            identifier = question_id(concept, number)
            for text in diagnostic.options_for(identifier):
                if text != item["answer"]:
                    yield concept, identifier, text


def _grade(identifier, text):
    options = diagnostic.options_for(identifier)
    session = SimpleNamespace(quiz_pending={identifier: {"options": options, "served_at": time.time()}}, quiz_attempts=[])
    return diagnostic.grade(session, identifier, options.index(text), "medium"), session.quiz_attempts[-1]


def test_every_wrong_option_of_the_bank_has_exactly_one_kind_and_only_related_ones_are_confusions():
    kinds = {"own": 0, "related": 0, "unrelated": 0, "other": 0}
    for concept, _identifier, text in _wrong_options():
        source, origin = diagnostic.option_source(text, concept), diagnostic.option_origin(text, concept)
        if misconceptions.identify(concept, text):
            kinds["own"] += 1
            assert origin is None
        elif source and source[1] != "unrelated":
            kinds["related"] += 1
            assert origin == source[0] and (source[1] == "answer" or source[0] in RULES.get(concept, ()) or concept in RULES.get(source[0], ()))
        elif source:
            kinds["unrelated"] += 1
            assert origin is None
        else:
            kinds["other"] += 1
    print(f"wrong options by kind (AI-written records): {kinds}")
    assert kinds["own"] and kinds["related"] and kinds["unrelated"]  # all three kinds are reachable in the shipped bank
    assert kinds["related"] + kinds["unrelated"] > 0.2 * sum(kinds.values())  # cross-concept options are kept, not deleted


def test_picking_an_unrelated_record_records_no_confusion_and_no_misconception():
    concept, identifier, text = next((c, i, t) for c, i, t in _wrong_options() if (s := diagnostic.option_source(t, c)) and s[1] == "unrelated")
    verdict, attempt = _grade(identifier, text)
    assert "confused_with" not in attempt and "misconception" not in attempt and "misconception" not in verdict
    assert verdict["unrelated_option"]["about"] == diagnostic.option_source(text, concept)[0] and verdict["unrelated_option"]["correction"]


def test_picking_a_related_concepts_record_is_a_confusion_with_that_records_remediation():
    concept, identifier, text = next((c, i, t) for c, i, t in _wrong_options() if (s := diagnostic.option_source(t, c)) and s[1] != "unrelated")
    verdict, attempt = _grade(identifier, text)
    source = diagnostic.option_source(text, concept)
    assert attempt["confused_with"] == source[0] and verdict["misconception"]["about"] == source[0] and verdict["misconception"]["remediation"]
    assert verdict["misconception"]["id"] == misconceptions.identify(source[0], text)["id"]


def test_picking_the_concepts_own_misconception_is_attributed_to_it():
    concept, identifier, text = next((c, i, t) for c, i, t in _wrong_options() if misconceptions.identify(c, t))
    verdict, attempt = _grade(identifier, text)
    assert verdict["misconception"]["id"] == misconceptions.identify(concept, text)["id"] and "about" not in verdict["misconception"] and "confused_with" not in attempt


def test_the_audit_example_now_carries_the_remediation_of_its_curated_relation():
    # "The encoder sees the mask tokens." under a Transformer question is a Masked Autoencoder record; MAE is a curated dependent of Transformer, so the pick stays a possible
    # confusion, and it now comes with that record's remediation instead of none
    text = "The encoder sees the mask tokens."
    assert diagnostic.option_source(text, "Transformer") == ("Masked Autoencoder", "dependent") and diagnostic.option_origin(text, "Transformer") == "Masked Autoencoder"
    identifier = next(i for c, i, t in _wrong_options() if c == "Transformer" and t == text)
    verdict, _attempt = _grade(identifier, text)
    assert verdict["misconception"]["about"] == "Masked Autoencoder" and verdict["misconception"]["remediation"]


def test_the_options_of_every_question_are_deterministic():
    sample = [identifier for _c, identifier, _t in _wrong_options()][::40]
    assert all(diagnostic.options_for(identifier) == diagnostic.options_for(identifier) for identifier in sample)
