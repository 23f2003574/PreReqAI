"""A duration in another unit ('3 days' against '3 weeks') and a count given to a different dataset split ('test set' against 'validation set') are contradicted; the same duration in other words, other subjects and other splits with other numbers are not judged by these rules. Development cases written by an AI assistant (21 Dec 2026): not validation data; the held-out claim set was not consulted."""
import pytest

from backend.tutor import claim_support as cs

pytestmark = pytest.mark.prereqai

CONTRADICTED = [
    ('Training took 3 days.', 'Training took 3 weeks.'),
    ('Training took 30 seconds.', 'Training took 30 minutes.'),
    ('Training took 2 hours.', 'Training took 2 days.'),
    ('The test set has 500 examples.', 'The validation set has 500 examples.'),
    ('The training set has 500 examples.', 'The test set has 500 examples.'),
    ('The validation set contains 1500 questions.', 'The test set contains 1500 questions.'),
]
SUPPORTED = [
    ('Training took 3 days.', 'Training took 3 days on 8 GPUs.'),
    ('The test set has 500 examples.', 'The test set has 500 examples.'),
]
NOT_CONTRADICTED = [
    ('The test set has 500 examples.', 'The training set has 5000 examples and the test set has 500 examples.'),
    ('Training took 3 days.', 'Evaluation took 3 weeks.'),
]


@pytest.mark.parametrize("claim,passage", CONTRADICTED)
def test_the_conflicting_claim_is_contradicted(claim, passage):
    assert cs.assess(claim, [passage])[0]["verdict"] == "contradicted"


@pytest.mark.parametrize("claim,passage", SUPPORTED)
def test_the_matching_claim_is_supported(claim, passage):
    assert cs.assess(claim, [passage])[0]["verdict"] == "supported"


@pytest.mark.parametrize("claim,passage", NOT_CONTRADICTED)
def test_an_unrelated_measurement_is_not_contradicted(claim, passage):
    result = cs.assess(claim, [passage])
    assert not result or result[0]["verdict"] != "contradicted"
