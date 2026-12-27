"""A claim that states a span is compared as an interval (audit 27 Dec 2026): "between 32 and 128", "from 32 to 128" and "ranges from 32 to 128" were read as the single number 128,
so a batch size of 64 never supported them and "between 4 and 16 experts" was contradicted by 8 experts. What the passage allows inside the claim's span supports it, nothing in
common contradicts it, a partial overlap is insufficient evidence; a bound in the claim ("more than 200") is compared with a span the passage states."""
import pytest

from backend.tutor.claim_support import assess

pytestmark = pytest.mark.prereqai


@pytest.mark.parametrize("claim, passage, expected", [
    ("The batch size is between 32 and 128.", "We use a batch size of 64.", "supported"),
    ("The batch size ranges from 32 to 128.", "We use a batch size of 64.", "supported"),
    ("The batch size is between 256 and 512.", "We use a batch size of 64.", "contradicted"),
    ("The batch size is between 32 and 128.", "The batch size is between 32 and 128.", "supported"),
    ("The batch size ranges from 100 to 300.", "The batch size is between 32 and 128.", "insufficient_evidence"),
    ("The batch size is between 64 and 96.", "The batch size is between 32 and 128.", "insufficient_evidence"),
    ("The batch size is more than 200.", "The batch size is between 32 and 128.", "contradicted"),
    ("The batch size is between 32 and 128.", "The batch size is more than 200.", "contradicted"),
    ("The model uses between 4 and 16 experts.", "The model uses 8 experts.", "supported"),
])
def test_a_claimed_span_is_an_interval(claim, passage, expected):
    assert assess(claim, [passage])[0]["verdict"] == expected


def test_between_two_things_is_no_span():
    assert assess("Attention flows between the encoder and decoder.", ["Attention flows between the encoder and decoder."])[0]["verdict"] == "supported"


def test_a_point_claim_against_a_passage_span_is_unchanged():
    assert assess("The batch size is 64.", ["The batch size is between 32 and 128."])[0]["verdict"] == "insufficient_evidence"
    assert assess("The batch size is 512.", ["The batch size is between 32 and 128."])[0]["verdict"] == "contradicted"
