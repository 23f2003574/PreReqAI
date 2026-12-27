"""A count qualified as a part of the whole (active, trainable parameters) is not contradicted by a bare count, which may be the total (audit 24 Dec 2026, completing the
total-vs-active task of 23 Dec): "Mixtral has 13B active parameters." against "Mixtral has 47B parameters." was CONTRADICTED."""
import pytest

from backend.tutor.claim_support import assess, quantity_conflict


def verdict(claim, passage):
    found = assess(claim, [passage])
    return found[0]["verdict"] if found else None


@pytest.mark.parametrize("claim, passage", [
    ("Mixtral has 13B active parameters.", "Mixtral has 47B parameters."),
    ("Mixtral has 47B parameters.", "Mixtral has 13B active parameters."),
    ("Mixtral has 12B trainable parameters.", "Mixtral has 47B parameters."),
    ("Mixtral has 47B total parameters.", "Mixtral has 13B active parameters."),
])
def test_a_part_count_against_a_bare_or_other_count_is_insufficient(claim, passage):
    assert verdict(claim, passage) == "insufficient_evidence"
    assert quantity_conflict(claim, passage) == ""


def test_the_same_qualified_count_is_supported():
    assert verdict("Mixtral has 13B active parameters.", "Mixtral has 13B active parameters.") == "supported"


@pytest.mark.parametrize("claim, passage", [
    ("Mixtral has 13B active parameters.", "Mixtral has 12B active parameters."),
    ("Mixtral has 12B parameters.", "Mixtral has 47B parameters."),
    ("Mixtral has 40B total parameters.", "Mixtral has 47B total parameters."),
])
def test_counts_of_the_same_measure_still_contradict(claim, passage):
    assert verdict(claim, passage) == "contradicted"


def test_qualifiers_that_are_not_parts_of_a_whole_are_unchanged():
    assert verdict("The model reaches a peak accuracy of 80%.", "The model reaches an accuracy of 70%.") == "contradicted"
