"""A claim that a quantity does not depend on X ("unaffected by", "independent of") is contradicted by a passage that ties it to the same X ("improves with", "scales with") and the reverse; two statements about different
subjects or different X stay unjudged, and two ways of saying the same independence agree. Development cases written by an AI assistant (20 Dec 2026 audit probe): not validation data."""
import pytest

from backend.tutor import claim_support as cs

pytestmark = pytest.mark.prereqai

CONTRADICTED = [
    ('Performance is unaffected by model size.', 'Performance improves with model size.'),
    ('Accuracy is independent of model size.', 'Accuracy scales with model size.'),
    ('Translation quality is independent of the training data size.', 'Translation quality depends on the training data size.'),
    ('Latency is unaffected by sequence length.', 'Latency grows with sequence length.'),
    ('Perplexity is insensitive to the learning rate.', 'Perplexity varies with the learning rate.'),
    ('Accuracy has no relationship with model size.', 'Accuracy scales with model size.'),
    ('Performance improves with model size.', 'Performance is unaffected by model size.'),
    ('Loss depends on batch size.', 'Loss is independent of batch size.'),
    ('Accuracy scales with model depth.', 'Accuracy is invariant to model depth.'),
    ('Memory use varies with context length.', 'Memory use is regardless of context length.'),
]
SUPPORTED = [
    ('Performance is unaffected by model size.', 'Performance is independent of model size.'),
    ('Accuracy improves with model size.', 'Accuracy scales with model size.'),
    ('Loss depends on batch size.', 'Loss varies with batch size.'),
    ('Latency is unaffected by sequence length.', 'Latency does not depend on sequence length.'),
    ('Accuracy does not depend on model size.', 'Accuracy is unaffected by model size.'),
]
UNRELATED = [
    ('Latency is unaffected by batch size.', 'Latency grows with sequence length.'),
    ('Accuracy improves with model size.', 'Latency is independent of model size.'),
    ('Quality is independent of the learning rate.', 'Quality improves with model size.'),
    ('Throughput improves with batch size.', 'Throughput is unaffected by sequence length.'),
    ('Accuracy improves with model size.', 'Accuracy depends on model size and training data.'),
    ('Accuracy improves with model size.', 'Accuracy depends on training data and model size.'),
    ('Loss is unaffected by dropout.', 'Loss improves with training steps.'),
    ('Memory is unaffected by the number of experts.', 'Compute depends on the number of experts.'),
]


@pytest.mark.parametrize("claim,passage", CONTRADICTED)
def test_independence_against_dependence_is_contradicted(claim, passage):
    assert cs.assess(claim, [passage])[0]["verdict"] == "contradicted"


@pytest.mark.parametrize("claim,passage", SUPPORTED)
def test_two_wordings_of_the_same_relation_are_supported(claim, passage):
    assert cs.assess(claim, [passage])[0]["verdict"] == "supported"


@pytest.mark.parametrize("claim,passage", UNRELATED)
def test_another_subject_or_another_factor_is_not_contradicted_by_this_rule(claim, passage):
    assert not cs._dependence_clash(claim, passage)
