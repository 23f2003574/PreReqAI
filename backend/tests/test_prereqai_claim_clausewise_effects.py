"""Effects are compared clause by clause, object by object (audit 27 Dec 2026): "Dropout reduces overfitting but increases training time." against "Dropout increases overfitting
but reduces training time." was supported, because both effect words stood in both sentences and the opposition cancelled out; and the same two facts in the other clause order
were contradicted as a reversal."""
import pytest

from backend.tutor.claim_support import _clause_effects, assess

pytestmark = pytest.mark.prereqai
DROPOUT = "Dropout increases overfitting but reduces training time."
AUX = "The auxiliary loss hurts perplexity but improves accuracy."


def _verdict(claim, passage):
    return assess(claim, [passage])[0]["verdict"]


@pytest.mark.parametrize("claim, passage", [
    ("Dropout reduces overfitting but increases training time.", DROPOUT),  # both swapped
    ("Dropout reduces overfitting but reduces training time.", DROPOUT),  # one swapped
    ("The auxiliary loss improves perplexity but hurts accuracy.", AUX),
])
def test_an_opposite_effect_on_the_same_object_is_contradicted(claim, passage):
    assert _verdict(claim, passage) == "contradicted"


@pytest.mark.parametrize("claim, passage", [
    (DROPOUT, DROPOUT),
    ("Dropout reduces training time but increases overfitting.", DROPOUT),  # the same facts, the other clause order
    ("The auxiliary loss improves accuracy but hurts perplexity.", AUX),
    ("A larger batch increases throughput.", "A larger batch increases throughput but reduces accuracy."),
])
def test_the_same_effects_in_any_clause_order_are_supported(claim, passage):
    assert _verdict(claim, passage) == "supported"


def test_the_effects_read():
    assert sorted(set(_clause_effects(DROPOUT).values())) == ["increases", "reduces"]
    assert _clause_effects("Summary A is picked less often than summary B.") == {}  # a comparative is not an effect verb


def test_earlier_effect_rules_are_unchanged():
    assert _verdict("The auxiliary loss hurts accuracy.", AUX) == "contradicted"
    assert _verdict("Dropout improves accuracy.", "Dropout hurts accuracy.") == "contradicted"
