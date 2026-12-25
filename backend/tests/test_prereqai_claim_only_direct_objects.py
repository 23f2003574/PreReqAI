""""Only" before a direct object is checked against the passage's list for the same verb (audit 28 Dec 2026): "The model uses only English data." against "The model uses English and
French data." was insufficient evidence, because the rule needed a preposition ("only on English text"). A count, an "or" list and another verb narrow no list."""
import pytest

from backend.tutor.claim_support import assess

pytestmark = pytest.mark.prereqai


@pytest.mark.parametrize("claim", ["The model uses only English data.", "The model only uses English data."])
def test_only_one_object_of_a_listed_pair_is_contradicted(claim):
    assert assess(claim, ["The model uses English and French data."])[0]["verdict"] == "contradicted"


@pytest.mark.parametrize("claim, passage, expected", [
    ("The model uses only two experts.", "The model uses two experts.", "supported"),
    ("The model uses only English data.", "The model uses English or French data.", "insufficient_evidence"),
    ("The model trains only English data.", "The model uses English and French data.", "insufficient_evidence"),
    ("The model is evaluated only on English text.", "The model is evaluated on English and French text.", "contradicted"),
])
def test_counts_or_lists_other_verbs_and_prepositions(claim, passage, expected):
    assert assess(claim, [passage])[0]["verdict"] == expected
