"""A duration written in another unit than the passage's ('3 days' for '72 hours', 'two weeks' for '14 days', '2 hours' for '120 minutes') is the same fact and is supported; a different span in any unit is still contradicted."""
import pytest

from backend.tutor import claim_support as cs

pytestmark = pytest.mark.prereqai

SUPPORTED = [
    ("Training the policy took 3 days on the cluster.", "Training the policy took 72 hours on the cluster."),
    ("Training took two weeks on the cluster.", "Training took 14 days on the cluster."),
    ("Warmup lasts 2 hours.", "Warmup lasts 120 minutes."),
    ("The context is 2 minutes long.", "The context is 120 seconds long."),
    ("Training the policy took 72 hours on the cluster.", "Training the policy took 3 days on the cluster."),
]
CONTRADICTED = [
    ("Training took 3 days on the cluster.", "Training took 80 hours on the cluster."),
    ("Training took 3 days on the cluster.", "Training took 3 weeks on the cluster."),
    ("Warmup lasts 2 hours.", "Warmup lasts 100 minutes."),
]


@pytest.mark.parametrize("claim,passage", SUPPORTED)
def test_the_same_span_in_another_unit_is_supported(claim, passage):
    assert cs.assess(claim, [passage])[0]["verdict"] == "supported"


@pytest.mark.parametrize("claim,passage", CONTRADICTED)
def test_a_different_span_is_contradicted(claim, passage):
    assert cs.assess(claim, [passage])[0]["verdict"] == "contradicted"


def test_a_duration_never_backs_a_count_of_something_else():
    result = cs.assess("The model has 72 layers.", ["Training took 72 hours on the cluster."])
    assert result[0]["verdict"] != "supported"
