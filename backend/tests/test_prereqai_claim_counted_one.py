"""A bare 'one' before a counted noun is a stated quantity ('routed to one expert' against 'two experts'), while 'one' as a pronoun ('one response is preferred over another') is not. Development cases written by an AI assistant (21 Dec 2026): not validation data; the held-out claim set was not consulted."""
import pytest

from backend.tutor import claim_support as cs

pytestmark = pytest.mark.prereqai

CONTRADICTED = [
    ('Each token is routed to one expert.', 'Each token is routed to two experts.'),
    ('The model has one layer.', 'The model has twelve layers.'),
    ('The model has one expert per token.', 'The model has two experts per token.'),
    ('The model uses one attention head.', 'The model uses eight attention heads.'),
    ('Each token selects one expert.', 'Each token selects two experts.'),
]
SUPPORTED = [
    ('Each token is routed to two experts.', 'Each token is routed to two experts.'),
    ('Each token is routed to one expert.', 'Each token is routed to one expert.'),
    ('Each token is routed to one expert.', 'Each token is routed to a single expert.'),
    ('One response is preferred over another.', 'Humans preferred one response over another.'),
]
NOT_CONTRADICTED = [
    ('One response is preferred over another.', 'The model has twelve responses per prompt.'),
    ('The paper studies one ones-based method.', 'The paper studies two methods.'),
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
