"""A paper's own abbreviations ("Chain of Thought (CoT)") reach the passages that use the other form, for that paper only."""
from types import SimpleNamespace as N

import pytest

from backend import retrieval

pytestmark = pytest.mark.prereqai


def _paper(*sentences):
    return N(paragraphs=[N(content=" ".join(sentences), page_number=1, section_title="Method")], pages=[])


def test_definitions_need_the_abbreviation_to_abbreviate_the_phrase():
    found = retrieval._local_terms(["We use Reward Shaping Network (RSN) here.", "The results (RL) were good.", "We study Proximal Policy Optimization (PPO) agents."])
    assert set(found) == {"rsn", "ppo"} and found["ppo"] == retrieval._tokens("Proximal Policy Optimization")


def test_the_abbreviation_in_a_question_brings_the_phrase_and_the_reverse():
    local = retrieval._local_terms(["We call this Gated Sparse Mixing (GSM) throughout."])
    assert set(retrieval._local_expansion("How does GSM work?", {"gsm"}, local)) == {t for t in retrieval._tokens("Gated Sparse Mixing")}
    assert "gsm" in retrieval._local_expansion("How does gated sparse mixing work?", set(), local)
    assert retrieval._local_expansion("How does something else work?", set(), local) == {}


def test_a_definition_in_one_paper_does_not_leak_into_another():
    one = retrieval._index(_paper("Gated Sparse Mixing (GSM) routes tokens to experts.", "Experts are chosen per token by a router."))
    other = retrieval._index(_paper("The GSM station opened in 1990.", "Trains stop there."))
    assert "gsm" in one["local"] and other["local"] == {}
