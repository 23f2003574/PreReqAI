"""Scientific-notation values keep their qualifier (peak or minimum learning rate), a claim with another value is contradicted even with two shared terms, and a decimal is compared with a scientific value. Development cases written by an AI assistant (21 Dec 2026): not validation data; the held-out claim set was not consulted."""
import pytest

from backend.tutor import claim_support as cs

pytestmark = pytest.mark.prereqai

CONTRADICTED = [
    ('The minimum learning rate is 1e-4.', 'The peak learning rate is 1e-4 and the minimum learning rate is 1e-6.'),
    ('The learning rate is 3e-4.', 'The learning rate is 1e-6.'),
    ('The peak learning rate is 1e-6.', 'The peak learning rate is 1e-4 and the minimum learning rate is 1e-6.'),
    ('The learning rate is 3 x 10^-4.', 'The learning rate is 3e-5.'),
    ('The weight decay is 0.1.', 'The weight decay is 1e-2.'),
]
SUPPORTED = [
    ('The peak learning rate is 1e-4.', 'The peak learning rate is 1e-4 and the minimum learning rate is 1e-6.'),
    ('The minimum learning rate is 1e-6.', 'The peak learning rate is 1e-4 and the minimum learning rate is 1e-6.'),
    ('The learning rate is 3e-4.', 'The learning rate is 3 x 10^-4.'),
    ('The learning rate is 3e-4.', 'We set the learning rate to 3e-4.'),
]
NOT_CONTRADICTED = [
    ('The weight decay is 1e-2.', 'The learning rate is 3e-4.'),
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
