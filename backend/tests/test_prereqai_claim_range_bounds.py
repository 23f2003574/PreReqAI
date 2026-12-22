"""A bound is checked against the passage's bound: "at least 2" does not back "at most 2" and "more than 2" rules out "no more than 2", even when the number and its qualifier ("per token") are the same.
Before 23 Dec 2026 both were supported, and "fewer than 10" against "more than 10" was only insufficient evidence."""
import pytest

from backend.tutor.claim_support import assess

pytestmark = pytest.mark.prereqai


def verdict(claim, passage):
    return assess(claim, [passage])[0]["verdict"]


@pytest.mark.parametrize("claim, passage", [
    ("No more than 2 experts are active per token.", "More than 2 experts are active per token."),
    ("Fewer than 10 examples are used for each task.", "More than 10 examples are used for each task."),
    ("More than 4 experts are active per token.", "2 experts are active per token."),
    ("At least 8 experts are active per token.", "Fewer than 8 experts are active per token."),
])
def test_disjoint_bounds_are_contradicted(claim, passage):
    assert verdict(claim, passage) == "contradicted"


@pytest.mark.parametrize("claim, passage", [
    ("At most 2 experts are active per token.", "At least 2 experts are active per token."),
    ("At least 2 experts are active per token.", "At most 2 experts are active per token."),
    ("At most 8 experts are active per token.", "At least 4 experts are active per token."),
])
def test_overlapping_bounds_are_unproven_not_supported(claim, passage):
    assert verdict(claim, passage) == "insufficient_evidence"


@pytest.mark.parametrize("claim, passage", [
    ("At least 2 experts are active per token.", "Exactly 2 experts are active per token."),
    ("At most 4 experts are active per token.", "2 experts are active per token."),
    ("At most 8 experts are active per token.", "At most 4 experts are active per token."),
    ("At least 2 experts are active per token.", "At least 4 experts are active per token."),
    ("2 experts are active per token.", "2 experts are active per token."),
    ("Mixtral has 47B parameters in total.", "Mixtral has 47B parameters in total but uses 13B active parameters per token."),
])
def test_bounds_the_passage_backs_stay_supported(claim, passage):
    assert verdict(claim, passage) == "supported"


def test_the_reason_names_both_bounds():
    reason = assess("No more than 2 experts are active per token.", ["More than 2 experts are active per token."])[0]["reason"]
    assert "at most 2" in reason and "more than 2" in reason
