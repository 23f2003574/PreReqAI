"""A claim that gives each clause the other clause's phase ("applied at inference time and disabled during training" for "applied during training and disabled at inference time") is contradicted, whether
the phase is followed by a noun ("time", "phase") or not. Development cases written by an AI assistant (15 Dec 2026 audit probe): not validation data."""
import pytest

from backend.tutor import claim_support as cs

pytestmark = pytest.mark.prereqai

PASSAGE = "Dropout is applied during training and is disabled at inference time."


@pytest.mark.parametrize("claim", ["Dropout is applied at inference time and is disabled during training.", "Dropout is applied at inference and is disabled during training time.",
                                   "Dropout is applied in the inference phase and is disabled in the training phase."])
def test_swapped_phases_are_contradicted(claim):
    passage = PASSAGE if "phase" not in claim else "Dropout is applied in the training phase and is disabled in the inference phase."
    assert cs.assess(claim, [passage])[0]["verdict"] == "contradicted"


@pytest.mark.parametrize("claim", [PASSAGE, "Dropout is disabled at inference time and is applied during training.", "Dropout is disabled at inference time."])
def test_the_faithful_phases_stay_supported(claim):
    assert cs.assess(claim, [PASSAGE])[0]["verdict"] == "supported"
