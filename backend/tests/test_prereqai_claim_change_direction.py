"""A change read the other way is judged by its ends (24 Dec 2026 audit task 11): "Accuracy increased from 60% to 70%." against "Accuracy decreased from 70% to 60%." was only
insufficient evidence, because "increased" is not a word of the passage. The opposite direction word now counts as the same term, so the reversed from/to ends contradict the claim."""
import pytest

from backend.tutor.claim_support import CONTRADICTED, SUPPORTED, assess

pytestmark = pytest.mark.prereqai


def verdict(claim, passage):
    return assess(claim, [passage])[0]["verdict"]


@pytest.mark.parametrize("claim,passage", [("Accuracy increased from 60% to 70%.", "Accuracy decreased from 70% to 60%."),
                                           ("Accuracy rose from 60% to 70%.", "Accuracy fell from 70% to 60%."),
                                           ("The error rate decreased from 30% to 20%.", "The error rate increased from 20% to 30%."),
                                           ("Accuracy increased from 60% to 70%.", "Accuracy increased from 70% to 60%.")])
def test_a_reversed_change_is_contradicted(claim, passage):
    assert verdict(claim, passage) == CONTRADICTED


def test_the_same_change_is_still_supported():
    assert verdict("Accuracy increased from 60% to 70%.", "Accuracy increased from 60% to 70%.") == SUPPORTED
    assert verdict("Accuracy rose from 60% to 70%.", "Accuracy rose from 60% to 70%.") == SUPPORTED


def test_an_opposite_word_without_from_to_is_not_counted_as_covered():
    assert verdict("Accuracy increased by 10 points.", "Accuracy decreased by 10 points.") != SUPPORTED
