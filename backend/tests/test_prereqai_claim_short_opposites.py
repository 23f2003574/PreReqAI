"""A two-term claim whose predicate has a known opposite is checked (audit 24 Dec 2026): "The policy is deterministic." had too few content terms to be a claim at all, so a model
answer saying it was accepted with a citation of "The policy is stochastic." Such a claim is now assessed, and contradicted when the cited sentence says the opposite; other two-term
sentences stay too vague to judge, as before."""
import json

import pytest

from backend.tutor import grounding
from backend.tutor.claim_support import assess, claims_of
from backend.tutor.tutor_provider import ProviderError

pytestmark = pytest.mark.prereqai


def verdict(claim, passage):
    found = assess(claim, [passage])
    return found[0]["verdict"] if found else None


def _evidence(sentence):
    return [{"passage_id": "p-1", "sentence": sentence, "page_number": 2, "section": "Method"}]


def _raw(quote):
    return json.dumps({"citations": [{"passage_id": "p-1", "quote": quote}]})


@pytest.mark.parametrize("answer, sentence", [
    ("The policy is deterministic.", "The policy is stochastic."),
    ("The reward is unbounded.", "The reward is bounded."),
    ("The weight is positive.", "The weight is negative."),
])
def test_a_model_answer_that_says_the_opposite_of_its_citation_is_refused(answer, sentence):
    with pytest.raises(ProviderError):
        grounding.verify(_raw(sentence.rstrip(".")), answer, _evidence(sentence))
    assert grounding.verify(_raw(sentence.rstrip(".")), sentence, _evidence(sentence))[0]["passage_id"] == "p-1"  # the citation's own words are grounded


@pytest.mark.parametrize("claim, passage", [
    ("The training is stable.", "The training is unstable."),
    ("The estimate is reliable.", "The estimate is unreliable."),
    ("The gradient is defined.", "The gradient is undefined."),
    ("The search is efficient.", "The search is inefficient."),
    ("The objective is convex.", "The objective is nonconvex."),
    ("The policy is stochastic.", "The policy is deterministic."),
    ("The model is small.", "The model is large and sparse."),
])
def test_short_opposite_predicates_are_contradicted(claim, passage):
    assert verdict(claim, passage) == "contradicted"


@pytest.mark.parametrize("claim, passage", [("The policy is stochastic.", "The policy is stochastic."), ("The model is large.", "The model is large and sparse."),
                                            ("The training is stable.", "Training is stable throughout.")])
def test_the_same_predicate_is_never_contradicted(claim, passage):
    assert verdict(claim, passage) in (None, "supported")  # a short claim with nothing opposed to it stays unjudged, as before


def test_a_short_claim_is_only_admitted_when_the_passage_states_an_opposite_of_its_predicate():
    assert claims_of("The policy is deterministic.", "The policy is stochastic.") == ["The policy is deterministic."]
    assert claims_of("The policy is deterministic.", "The policy is learned.") == []
    assert claims_of("The policy is deterministic.") == []


def test_an_opposite_said_of_another_subject_is_not_a_contradiction():
    assert verdict("The policy is deterministic.", "The reward model is stochastic.") != "contradicted"


@pytest.mark.parametrize("sentence", ["The results are interesting.", "The paper is long.", "Results are shown.", "It is unstable."])
def test_other_short_sentences_are_still_not_claims(sentence):
    assert claims_of(sentence, "The paper reports results on stable training of long policies.") == []
