"""A number written in scientific notation ("3e-4", "3 x 10^-4") is compared like any other: a claim with another value is contradicted, the same value is supported. Development cases written
by an AI assistant (15 Dec 2026 audit probe): not validation data."""
import pytest

from backend.tutor import claim_support as cs

pytestmark = pytest.mark.prereqai

PASSAGE = "Training uses the Adam optimizer with a learning rate of 3e-4 for every model."


@pytest.mark.parametrize("claim", ["Training uses the Adam optimizer with a learning rate of 3e-3 for every model.", "Training uses the Adam optimizer with a learning rate of 1e-4 for every model.",
                                   "Training uses the Adam optimizer with a learning rate of 3 x 10^-5 for every model."])
def test_another_scientific_value_is_contradicted(claim):
    assert cs.assess(claim, [PASSAGE])[0]["verdict"] == "contradicted"


def test_the_same_value_is_supported():
    assert cs.assess(PASSAGE, [PASSAGE])[0]["verdict"] == "supported"
    assert cs.assess("The Adam optimizer is used with a learning rate of 3e-4 in every model.", [PASSAGE])[0]["verdict"] == "supported"
