"""Warm-up and decay are opposite schedule directions (24 Dec 2026 audit task 12): "The learning rate is warmed up linearly over 150 steps." was supported by "The learning rate is decayed
linearly over 150 steps." because every other word matched. The two directions of the same setting now contradict each other, unless the passage names both phases."""
import pytest

from backend.tutor.claim_support import CONTRADICTED, SUPPORTED, assess

pytestmark = pytest.mark.prereqai


def verdict(claim, passage):
    return assess(claim, [passage])[0]["verdict"]


@pytest.mark.parametrize("claim,passage", [("The learning rate is warmed up linearly over 150 steps.", "The learning rate is decayed linearly over 150 steps."),
                                           ("The learning rate is decayed linearly over 150 steps.", "The learning rate is warmed up linearly over 150 steps."),
                                           ("The learning rate is ramped up over 500 steps.", "The learning rate is annealed over 500 steps.")])
def test_the_opposite_direction_is_contradicted(claim, passage):
    assert verdict(claim, passage) == CONTRADICTED


@pytest.mark.parametrize("claim,passage", [("The learning rate is warmed up over 150 steps.", "The learning rate is warmed up over 150 steps and then decayed."),
                                           ("The learning rate is decayed with a cosine schedule.", "The learning rate is warmed up for 2000 steps. Then the learning rate is decayed with a cosine schedule."),
                                           ("The learning rate uses a warmup of 150 steps.", "We use a linear warmup of 150 steps for the learning rate."),
                                           ("The weight decay is 0.1 and the learning rate is warmed up.", "The weight decay is 0.1 and the learning rate is warmed up.")])
def test_sequential_phases_and_the_same_direction_are_supported(claim, passage):
    assert verdict(claim, passage) == SUPPORTED


def test_a_different_setting_is_not_compared():
    assert verdict("The temperature is annealed over 150 steps.", "The learning rate is warmed up over 150 steps.") != CONTRADICTED
