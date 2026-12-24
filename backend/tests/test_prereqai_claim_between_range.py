"""A "between A and B" range bounds the thing it counts (audit 26 Dec 2026): "The batch size is 256." against "We use a batch size between 32 and 128." was insufficient ("the passages
state no number of batch size") while "from 32 to 128" and "32-128" were contradicted. A value outside the range is contradicted; a value inside it, the boundaries included, is
insufficient_evidence (pinned): a range does not say which value was used."""
import pytest

from backend.tutor.claim_support import _between_ranges, assess

pytestmark = pytest.mark.prereqai
RANGE = "We use a batch size between 32 and 128."


def _verdict(claim, passage=RANGE):
    return assess(claim, [passage])[0]["verdict"]


@pytest.mark.parametrize("claim", ["The batch size is 256.", "The batch size is 16."])
def test_a_value_outside_the_range_is_contradicted(claim):
    assert _verdict(claim) == "contradicted"


@pytest.mark.parametrize("claim", ["The batch size is 64.", "The batch size is 32.", "The batch size is 128."])
def test_a_value_inside_the_range_or_on_its_boundary_is_insufficient(claim):
    assert _verdict(claim) == "insufficient_evidence"


def test_a_range_before_the_counted_noun():
    assert _verdict("We sample 512 tokens per batch.", "We sample between 32 and 128 tokens per batch.") == "contradicted"


def test_a_range_of_another_thing_is_not_compared():
    assert _verdict("The learning rate is 0.5.") != "contradicted"


def test_between_two_nouns_is_no_range():
    assert _between_ranges("Attention is computed between the encoder and decoder.") == []
    assert _verdict("Attention connects the encoder and the decoder.", "Attention is computed between the encoder and decoder.") != "contradicted"


def test_the_ranges_read():
    assert _between_ranges(RANGE) == [(32.0, 128.0, "size", ("batch",))]
    assert _between_ranges("We sample between 32 and 128 tokens per batch.") == [(32.0, 128.0, "token", ())]


def test_from_to_is_unchanged():
    assert _verdict("The batch size is 256.", "We use a batch size from 32 to 128.") == "contradicted"
