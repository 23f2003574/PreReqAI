"""A claim naming one member of a closed family (absolute, learned, rotary position embeddings; named optimizers; activations; normalisations) is contradicted by a passage naming a different member of the same family; a passage naming several members, or a member in another role, is not compared. Development cases written by an AI assistant (21 Dec 2026): not validation data; the held-out claim set was not consulted."""
import pytest

from backend.tutor import claim_support as cs

pytestmark = pytest.mark.prereqai

CONTRADICTED = [
    ('The model uses absolute position embeddings.', 'The model uses rotary position embeddings.'),
    ('The model uses learned position embeddings.', 'The model uses sinusoidal position encodings.'),
    ('The model uses rotary position embeddings.', 'The model uses relative position embeddings.'),
    ('The model uses ALiBi position encodings.', 'The model uses rotary position encodings.'),
    ('We train with the SGD optimizer.', 'We train with the Adafactor optimizer.'),
    ('The model uses a ReLU activation.', 'The model uses a SwiGLU activation.'),
    ('The model uses layer normalization.', 'The model uses RMS normalization.'),
]
SUPPORTED = [
    ('The model uses rotary position embeddings.', 'The model uses rotary position embeddings.'),
    ('The model uses RoPE position embeddings.', 'The model uses rotary position embeddings.'),
]
NOT_CONTRADICTED = [
    ('The model uses rotary position embeddings.', 'The model replaces absolute position embeddings with rotary position embeddings.'),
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
