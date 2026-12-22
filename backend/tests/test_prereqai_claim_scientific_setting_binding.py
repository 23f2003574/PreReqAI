"""A value in scientific notation belongs to the setting it is stated for: another setting's value in the same sentence does not support a claim, and one value may be written in several ways."""
import pytest

from backend.tutor import claim_support as cs

pytestmark = pytest.mark.prereqai
TWO = "The weight decay is 1e-3 and the learning rate is 1e-2."
ORDERED = "The learning rate and weight decay are 1e-4 and 1e-2, respectively."
PEAK = "The peak learning rate is 3e-4 and the final learning rate is 1e-5."
ADAM = "We train with Adam, a learning rate of 3e-4 and a weight decay of 1e-2."
AFTER = "The learning rate was set to 1e-4 for all experiments, with 1e-2 for the weight decay."


def verdict(claim, passage):
    return cs.assess(claim, [passage])[0]


@pytest.mark.parametrize("claim, passage", [
    ("The weight decay is 1e-2.", TWO), ("The learning rate is 1e-3.", TWO), ("The learning rate is 0.001.", TWO), ("The learning rate is 1e-2.", ORDERED), ("The peak learning rate is 1e-5.", PEAK),
    ("The weight decay is 3e-4.", ADAM), ("The weight decay is 1e-4.", AFTER), ("The dropout rate is 1e-4.", "The learning rate is 1e-4 and the dropout rate is 0.1."),
    ("The learning rate of the decoder is 1e-4.", "The learning rate of the encoder is 1e-4 and the learning rate of the decoder is 1e-5."),
])
def test_another_settings_value_contradicts_the_claim(claim, passage):
    found = verdict(claim, passage)
    assert found["verdict"] == "contradicted" and "for the" in found["reason"]


@pytest.mark.parametrize("claim, passage", [
    ("The weight decay is 1e-3.", TWO), ("The learning rate is 1e-2.", TWO), ("The learning rate is 1 x 10^-2.", TWO), ("The learning rate is 0.01.", TWO),  # one value, three ways
    ("The learning rate is 1e-2.", "The learning rate is 0.01 and the weight decay is 0.1."),
    ("The weight decay is 1e-2.", ORDERED), ("The learning rate and weight decay are 1e-4 and 1e-2, respectively.", ORDERED), ("The final learning rate is 1e-5.", PEAK),
    ("We use a learning rate of 3e-4 with Adam.", ADAM), ("The learning rate is set to 1e-4.", AFTER),
    ("The learning rates were 1e-4 and 3e-4.", "We tried learning rates of 1e-4, 3e-4 and 1e-3."), ("The learning rate is decayed to 1e-6.", "The learning rate starts at 1e-4 and is decayed to 1e-6."),
])
def test_a_settings_own_value_supports_the_claim_however_it_is_written(claim, passage):
    assert verdict(claim, passage)["verdict"] == "supported"


def test_a_value_the_passage_never_states_is_still_contradicted():
    assert verdict("The learning rate is 5e-5.", TWO)["verdict"] == "contradicted"


def test_a_decimal_does_not_borrow_another_settings_value():
    assert verdict("The weight decay is 0.01.", TWO)["verdict"] == "contradicted"


@pytest.mark.parametrize("text, expected", [
    (TWO, [(0.001, ["weight", "decay"]), (0.01, ["learning", "rate"])]),
    (ORDERED, [(0.0001, ["learning", "rate"]), (0.01, ["weight", "decay"])]),
    (AFTER, [(0.0001, ["learning", "rate"]), (0.01, ["weight", "decay"])]),
    ("A 1e-4 learning rate was used.", [(0.0001, ["learning", "rate"])]),
])
def test_the_setting_each_value_is_stated_for(text, expected):
    assert cs._settings(text) == expected
