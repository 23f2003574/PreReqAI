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
