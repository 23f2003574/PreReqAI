"""Number words are compared like digits, and "averaged over three seeds" names a span, not "more than three". Development cases written by an AI assistant (20 Dec 2026 audit probe): not validation data."""
import pytest

from backend.tutor import claim_support as cs

pytestmark = pytest.mark.prereqai

CONTRADICTED = [
    ("Results are averaged over three seeds.", "Results are averaged over five seeds."),
    ("Results are averaged over 3 seeds.", "Results are averaged over five seeds."),
    ("The model uses two experts per token.", "The model uses eight experts per token."),
    ("The model has twelve layers.", "The model has 24 layers."),
    ("The model has six layers.", "The model has thirty-two layers."),
    ("Training uses four GPUs.", "Training uses 8 GPUs."),
    ("The network has ten heads.", "The network has sixteen heads."),
    ("The model was trained for three epochs.", "The model was trained for five epochs."),
    ("The benchmark has twenty tasks.", "The benchmark has fifty tasks."),
    ("The runs were repeated over ten seeds.", "The runs were repeated over five seeds."),
    ("Experiments use a hundred samples.", "Experiments use two hundred samples."),
    ("Each layer has four experts.", "Each layer has 8 experts."),
    ("The model has 16 experts per token.", "The model uses 2 experts per token out of 8."),
]
SUPPORTED = [
    ("Results are averaged over five seeds.", "Results are averaged over five seeds."),
    ("Results are averaged over 5 seeds.", "Results are averaged over five seeds."),
    ("The model uses two experts per token.", "The model uses 2 experts per token out of 8."),
    ("The model has twelve layers.", "The model has 12 layers."),
    ("The network has sixteen heads.", "The network has 16 heads."),
    ("The runs were repeated over ten seeds.", "The runs were repeated over 10 seeds."),
]


@pytest.mark.parametrize("claim,passage", CONTRADICTED)
def test_another_number_word_is_contradicted(claim, passage):
    assert cs.assess(claim, [passage])[0]["verdict"] == "contradicted"


@pytest.mark.parametrize("claim,passage", SUPPORTED)
def test_the_same_number_in_other_words_is_supported(claim, passage):
    assert cs.assess(claim, [passage])[0]["verdict"] == "supported"


def test_more_than_still_reads_as_a_lower_bound():
    assert cs.assess("Results are averaged over more than three seeds.", ["Results are averaged over five seeds."])[0]["verdict"] != "contradicted"
    assert cs.quantities("The score is over five points.")[0][2] == "gt"
