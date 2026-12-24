""""Only" before an active verb and before a two-word object is checked against the passage's list (audit 27 Dec 2026): "The model only evaluates on English text." and "evaluated only
on English text" against "evaluated on English and French text" were insufficient evidence. A count ("only two experts"), a position ("only the last layer"), an "or" list and a
different verb are not lists the claim narrows."""
import pytest

from backend.tutor.claim_support import assess

pytestmark = pytest.mark.prereqai


@pytest.mark.parametrize("claim, passage", [
    ("The model only evaluates on English text.", "The model evaluates on English and French text."),
    ("The model is evaluated only on English text.", "The model is evaluated on English and French text."),
    ("The model is trained only on English.", "The model is trained on English, French and German."),
])
def test_only_against_a_longer_list_is_contradicted(claim, passage):
    assert assess(claim, [passage])[0]["verdict"] == "contradicted"


@pytest.mark.parametrize("claim, passage, expected", [
    ("Only two experts are used per token.", "Two experts are used per token.", "supported"),
    ("Only the last layer is fine-tuned.", "The last layer is fine-tuned.", "insufficient_evidence"),
    ("The model is evaluated only on English text.", "The model is evaluated on English or French text.", "insufficient_evidence"),
    ("The model is trained only on English text.", "The model is evaluated on English and French text.", "insufficient_evidence"),
])
def test_counts_positions_or_lists_and_other_verbs_are_not_narrowed_lists(claim, passage, expected):
    assert assess(claim, [passage])[0]["verdict"] == expected
