"""A claim that hands two verbs each other's object ("pretrained on code and fine-tuned on text" for "pretrained on text and fine-tuned on code") is contradicted; the same assignment, in either order of
the clauses, stays supported. Development cases written by an AI assistant (15 Dec 2026 audit probe): not validation data."""
import pytest

from backend.tutor import claim_support as cs

pytestmark = pytest.mark.prereqai

PASSAGE = "The model was pretrained on text and then fine-tuned on code."


@pytest.mark.parametrize("claim", ["The model was pretrained on code and then fine-tuned on text.", "The model was fine-tuned on text and then pretrained on code."])
def test_swapped_objects_are_contradicted(claim):
    assert cs.assess(claim, [PASSAGE])[0]["verdict"] == "contradicted"


@pytest.mark.parametrize("claim", [PASSAGE, "The model was fine-tuned on code after it was pretrained on text."])
def test_the_same_assignment_stays_supported(claim):
    assert cs.assess(claim, [PASSAGE])[0]["verdict"] == "supported"
