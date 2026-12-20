"""A value belongs to the measurement it was stated for: "peak 10 GB" is not backed by "average 10 GB, peak 16 GB", and a KL constraint is not an entropy constraint. Same number under another qualifier is a contradiction,
the right qualifier stays supported. Development cases written by an AI assistant (20 Dec 2026 audit probe): not validation data."""
import pytest

from backend.tutor import claim_support as cs

pytestmark = pytest.mark.prereqai

CONTRADICTED = [
    ('The peak memory is 10 GB.', 'The average memory is 10 GB and the peak memory is 16 GB.'),
    ('The average memory is 16 GB.', 'The average memory is 10 GB and the peak memory is 16 GB.'),
    ('The maximum batch size is 64.', 'The minimum batch size is 64 and the maximum batch size is 256.'),
    ('The average latency is 90 ms.', 'The median latency is 40 ms and the maximum latency is 90 ms.'),
    ('The reward is maximised subject to an entropy constraint.', 'The reward is maximised subject to a KL constraint.'),
    ('The policy is regularised with a KL penalty.', 'The policy is regularised with an entropy penalty.'),
    ('The objective adds an entropy bonus.', 'The objective adds a KL divergence term to the reward.'),
]
SUPPORTED = [
    ('The peak memory is 16 GB.', 'The average memory is 10 GB and the peak memory is 16 GB.'),
    ('The average memory is 10 GB.', 'The average memory is 10 GB and the peak memory is 16 GB.'),
    ('The maximum batch size is 256.', 'The minimum batch size is 64 and the maximum batch size is 256.'),
    ('The reward is maximised subject to a KL constraint.', 'The reward is maximised subject to a KL constraint.'),
    ('The reward is maximised subject to a KL divergence constraint.', 'The reward is maximised subject to a KL constraint.'),
]


@pytest.mark.parametrize("claim,passage", CONTRADICTED)
def test_a_value_under_another_qualifier_or_regulariser_is_contradicted(claim, passage):
    assert cs.assess(claim, [passage])[0]["verdict"] == "contradicted"


@pytest.mark.parametrize("claim,passage", SUPPORTED)
def test_the_value_under_its_own_qualifier_is_supported(claim, passage):
    assert cs.assess(claim, [passage])[0]["verdict"] == "supported"


def test_the_qualifier_stays_with_its_own_clause():
    assert cs._qualifier_clash("The peak memory is 10 GB.", ["The average memory is 10 GB and the peak memory is 16 GB."])
    assert not cs._qualifier_clash("The peak memory is 16 GB.", ["The average memory is 10 GB and the peak memory is 16 GB."])
