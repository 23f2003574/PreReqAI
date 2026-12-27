"""A "top-N" count is a count (audit 24 Dec 2026): "The router selects the top-2 experts." against "The router selects the top-1 expert." was only INSUFFICIENT, because the hyphen
hid the number, while "top 2 experts" against "top 1 expert" was contradicted. A top-N metric ("top-1 accuracy") is a measure, not a count of the noun."""
import pytest

from backend.tutor.claim_support import assess, quantity_phrases

pytestmark = pytest.mark.prereqai


def verdict(claim, passage):
    found = assess(claim, [passage])
    return found[0]["verdict"] if found else None


@pytest.mark.parametrize("claim, passage", [
    ("The router selects the top-2 experts.", "The router selects the top-1 expert."),
    ("The router selects the top-1 expert.", "The router selects the top-2 experts."),
    ("The router selects the top 2 experts for each token.", "The router selects the top 1 expert for each token."),
    ("Each token is sent to the top-2 experts.", "Each token is sent to two experts."),
])
def test_a_different_top_n_count_is_contradicted(claim, passage):
    assert verdict(claim, passage) == ("supported" if "two experts" in passage else "contradicted")


def test_the_same_top_n_count_is_supported():
    assert verdict("The router selects the top-2 experts.", "The router selects the top-2 experts.") == "supported"


def test_top_n_is_read_as_the_count_of_its_noun():
    assert quantity_phrases("The router selects the top-2 experts.") == [(2.0, "eq", "expert", ())]


@pytest.mark.parametrize("sentence", ["The model reaches 80% top-1 accuracy.", "The top-5 error rate is 3.6%."])
def test_a_top_n_metric_is_not_a_count(sentence):
    assert not any(head in ("accuracy", "error", "rate") for _, _, head, _ in quantity_phrases(sentence))


def test_top_1_accuracy_against_top_5_accuracy_is_not_an_expert_count_conflict():
    assert verdict("The model reaches 80% top-1 accuracy.", "The model reaches 80% top-5 accuracy.") != "contradicted"
