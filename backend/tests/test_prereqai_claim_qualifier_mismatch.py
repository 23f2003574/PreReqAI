"""Differently qualified quantities are not compared (24 Dec 2026 audit task 9): "Mixtral has 47B total parameters." was contradicted by "Mixtral has 13B active parameters.", although
the total and the active count measure different things. Such a pair is now insufficient evidence; the same qualifier with another value is still a contradiction."""
import pytest

from backend.tutor.claim_support import CONTRADICTED, INSUFFICIENT, SUPPORTED, assess

pytestmark = pytest.mark.prereqai


def verdict(claim, passage):
    return assess(claim, [passage])[0]["verdict"]


@pytest.mark.parametrize("claim,passage", [("Mixtral has 47B total parameters.", "Mixtral has 13B active parameters."),
                                           ("Mixtral has 13B active parameters.", "Mixtral has 47B total parameters."),
                                           ("The model has 7B trainable parameters.", "The model has 13B total parameters.")])
def test_a_different_qualifier_is_not_a_contradiction(claim, passage):
    assert verdict(claim, passage) == INSUFFICIENT


def test_the_same_qualifier_with_another_value_is_still_contradicted():
    assert verdict("Mixtral has 47B total parameters.", "Mixtral has 45B total parameters.") == CONTRADICTED


def test_an_unqualified_count_is_still_compared():
    assert verdict("Mixtral has 47B parameters.", "Mixtral has 47B total parameters.") == SUPPORTED
    assert verdict("Mixtral has 40B parameters.", "Mixtral has 47B total parameters.") == CONTRADICTED
