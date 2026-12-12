"""Quantity-aware claim verification: number words, fractions, percentages versus factors and comparatives are compared with what the passages state. The cases are AI-written PROVISIONAL tuning data (see the fixture)."""
import json
from pathlib import Path

import pytest

from backend.tutor import claim_support

pytestmark = pytest.mark.prereqai
DATA = json.loads((Path(__file__).resolve().parents[1] / "prereqai_eval" / "fixtures" / "claim_quantities.json").read_text(encoding="utf-8"))
CASES = [(c["claim"], c["expected"]) for c in DATA["cases"]]


def test_the_fixture_says_it_is_provisional_and_large_enough():
    assert DATA["status"] == "ai_written_unreviewed" and "PROVISIONAL" in DATA["provenance"] and len(CASES) >= 30


@pytest.mark.parametrize("claim,expected", CASES)
def test_the_verdict_follows_the_quantity_the_passages_state(claim, expected):
    assert claim_support.assess(claim, DATA["passages"])[0]["verdict"] == expected


def test_a_number_the_passages_do_not_state_is_not_called_a_contradiction():
    verdict = claim_support.assess("GQA uses 8 key-value heads and was trained for 90 epochs on the corpus.", DATA["passages"])[0]
    assert verdict["verdict"] != "supported"


def test_quantities_read_words_fractions_percentages_and_factors():
    got = {(k, round(v, 4), r) for k, v, r, _, _ in claim_support.quantities("It used one twentieth, 5%, five times, fewer than eight heads and GQA-8 on T5 in 2018.")}
    assert got == {("ratio", 0.05, "eq"), ("ratio", 5.0, "eq"), ("count", 8.0, "lt")}


@pytest.mark.parametrize("text,value", [
    ("1.5 million", 1_500_000), ("two hundred thousand", 200_000), ("65M parameters", 65_000_000), ("1,500,000", 1_500_000), ("1.2B parameters", 1_200_000_000),
    ("4k tokens", 4_000), ("twenty-five", 25), ("one hundred twenty three", 123), ("a million", 1_000_000), ("one million two hundred thousand", 1_200_000), ("3 billion", 3e9), ("0.5", 0.5),
])
def test_magnitude_words_suffixes_and_separators_compose_into_one_number(text, value):
    assert claim_support.number_value(text) == pytest.approx(value)


def test_magnitude_values_are_shown_the_way_a_reader_writes_them():
    assert claim_support.show_number(claim_support.number_value("1.5 million")) == "1,500,000"
    assert claim_support.show_number(claim_support.number_value("two hundred thousand")) == "200,000"


def test_a_phrase_of_number_words_is_one_quantity_not_several():
    assert [(k, v, n) for k, v, _, _, n in claim_support.quantities("It was trained for two hundred thousand steps.")] == [("count", 200_000.0, "step")]
    assert [(v, n) for _, v, _, _, n in claim_support.quantities("It was trained for 1.5 million steps.")] == [(1_500_000.0, "step")]
    assert [v for _, v, _, _, _ in claim_support.quantities("Heads of 8,16 and 32 were tried.")] == [8.0, 16.0, 32.0]  # a list is not 816


@pytest.mark.parametrize("sentence", ["LLaMA-13B was evaluated.", "Figure 3B is shown above.", "A 100m sprint.", "The 5b variant.", "GPT-3 and T5 in 2019."])
def test_letters_are_not_magnitudes_without_a_number_that_counts_something(sentence):
    assert claim_support.quantities(sentence) == []


def test_conflicting_magnitudes_are_contradicted_and_equal_ones_supported():
    passage = ["The base model was pretrained for 1,500,000 steps on a corpus of two hundred thousand documents."]
    verdict = claim_support.assess("The base model was pretrained for two million steps on the corpus.", passage)[0]
    assert verdict["verdict"] == "contradicted" and "2,000,000" in verdict["reason"] and "1,500,000" in verdict["reason"]
    for claim in ("The base model was pretrained for 1.5 million steps on the corpus.", "The base model was pretrained for 1.5M steps on the corpus."):
        assert claim_support.assess(claim, passage)[0]["verdict"] == "supported", claim


def test_a_number_written_differently_still_must_be_stated_somewhere():
    passage = ["The base model was pretrained for 1,500,000 steps on the corpus."]
    assert claim_support.assess("The base model was pretrained for 1.5 million steps on 40 GPUs.", passage)[0]["verdict"] != "supported"


# Inequalities. A passage that bounded a number ('more than 8') was left to the other rules, which read the bound's words as polarity or direction: 'at least 8' contradicted a claimed 'more than 4' (least/more),
# 'no more than 8' contradicted a claimed 6 (a negation), a claimed 4 against 'more than 8' was only insufficient, and '12 heads' did not support 'more than 8 heads' because the 8 was not in the passage.
HEADS = "The model uses {} attention heads in every layer."


@pytest.mark.parametrize("passage,claim,verdict", [
    ("more than 8", "12", "insufficient_evidence"),  # inside the range, but the passage does not say 12
    ("more than 8", "4", "contradicted"),
    ("more than 8", "8", "contradicted"),
    ("greater than 8", "more than 6", "supported"),
    ("fewer than 8", "12", "contradicted"),
    ("fewer than 8", "at most 10", "supported"),
    ("less than 8", "6", "insufficient_evidence"),
    ("at least 8", "more than 4", "supported"),
    ("at least 8", "at least 8", "supported"),
    ("at least 8", "fewer than 6", "contradicted"),
    ("at least 8", "8", "insufficient_evidence"),
    ("at most 8", "8", "insufficient_evidence"),
    ("at most 8", "at most 12", "supported"),
    ("at most 8", "more than 8", "contradicted"),
    ("no more than 8", "16", "contradicted"),
    ("no more than 8", "6", "insufficient_evidence"),  # not a negation the claim lacks
    ("no fewer than 8", "more than 2", "supported"),
    ("12", "more than 8", "supported"),
    ("12", "at least 12", "supported"),
    ("12", "fewer than 8", "contradicted"),
    ("12", "at most 10", "contradicted"),
    ("12", "no more than 12", "supported"),
])
def test_bounded_quantities_are_compared_as_ranges(passage, claim, verdict):
    assert claim_support.assess(HEADS.format(claim), [HEADS.format(passage)])[0]["verdict"] == verdict


def test_a_bound_stays_bound_to_its_noun():
    passage = ["The model uses more than 8 attention heads and 6 decoder layers."]
    assert claim_support.assess("The model uses 6 attention heads.", passage)[0]["verdict"] == "contradicted"  # 6 is the layers' number; the heads are more than 8
    assert claim_support.assess("The model uses more than 4 attention heads.", passage)[0]["verdict"] == "supported"
    assert claim_support.assess("The model uses at least 9 decoder layers.", passage)[0]["verdict"] == "contradicted"
    assert claim_support.assess("The model uses at least 9 key-value heads.", passage)[0]["verdict"] == "insufficient_evidence"  # another phrase


def test_comparator_words_are_not_read_as_negation_or_direction():
    assert claim_support.without_comparators("no more than 8 heads and at least two million steps") == "8 heads and two million steps"
    assert claim_support.without_comparators("its norm exceeds a chosen threshold") == "its norm exceeds a chosen threshold"  # no number: a real direction word stays
    assert claim_support.compare_quantities((4, "gt", False), (8, "ge")) == "supports" and claim_support.compare_quantities((8, "eq", False), (8, "ge")) == "open"
    assert claim_support.compare_quantities((8, "gt", False), (8, "eq")) == "contradicts" and claim_support.compare_quantities((8, "le", False), (8, "lt")) == "supports"


def test_a_contradicted_bound_says_both_ranges():
    verdict = claim_support.assess(HEADS.format("fewer than 6"), [HEADS.format("at least 8")])[0]
    assert verdict["verdict"] == "contradicted" and "fewer than 6" in verdict["reason"] and "at least 8" in verdict["reason"]
