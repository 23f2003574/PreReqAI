"""A short sentence that names a member of a closed family ('The optimizer is RMSprop.') is a claim and is checked, in the claim verifier and in the model-answer grounding that calls it; generic short sentences stay out. Development cases written by an AI assistant (21 Dec 2026): not validation data; the held-out claim set was not consulted."""
import pytest

from backend.tutor import claim_support as cs

pytestmark = pytest.mark.prereqai

CONTRADICTED = [
    ('The optimizer is Adam.', 'The optimizer is RMSprop.'),
    ('Adam is used as the optimizer.', 'RMSprop is used as the optimizer.'),
    ('The activation is ReLU.', 'The activation is SwiGLU.'),
]
SUPPORTED = [
    ('The optimizer is RMSprop.', 'We use the RMSprop optimizer.'),
    ('The optimizer is RMSprop.', 'The optimizer is RMSprop.'),
    ('Adam is the optimizer.', 'Adam is the optimizer.'),
]
NOT_CONTRADICTED = [
    ('It is good.', 'The optimizer is RMSprop.'),
    ('This works well.', 'The optimizer is RMSprop.'),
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


def test_a_short_named_claim_is_extracted_and_generic_fragments_are_not():
    assert cs.claims_of("The optimizer is RMSprop.") == ["The optimizer is RMSprop."]
    assert cs.claims_of("It is good. This works well. GQA helps.") == []


def test_a_model_answer_with_a_wrong_short_claim_is_rejected_by_the_grounding():
    import json

    from backend.tutor import grounding
    from backend.tutor.tutor_provider import ProviderError

    passage = {"passage_id": "p-1", "sentence": "The optimizer is RMSprop with a learning rate of one.", "page_number": 20, "section": "B Details"}
    raw = json.dumps({"answer": "The optimizer is Adam.", "citations": [{"passage_id": "p-1", "quote": "The optimizer is RMSprop with a learning rate"}]})
    with pytest.raises(ProviderError):
        grounding.verify(raw, "The optimizer is Adam.", [passage])
    ok = json.dumps({"answer": "The optimizer is RMSprop.", "citations": [{"passage_id": "p-1", "quote": "The optimizer is RMSprop with a learning rate"}]})
    assert grounding.verify(ok, "The optimizer is RMSprop.", [passage])
