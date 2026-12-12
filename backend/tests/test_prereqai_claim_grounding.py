import json

import pytest

from backend.prereqai_eval import answer_grounding
from backend.tutor import claim_support, grounding
from backend.tutor.tutor_provider import ProviderError

pytestmark = pytest.mark.prereqai
DATA = json.loads(answer_grounding.CLAIMS.read_text(encoding="utf-8"))
PASSAGE = "Mixtral routes every token to two of its eight experts at each layer."


def _raw(answer, quote="routes every token to two of its eight experts"):
    return json.dumps({"answer": answer, "citations": [{"passage_id": "p1", "quote": quote}]})


def _verify(answer, quote="routes every token to two of its eight experts"):
    evidence = [{"passage_id": "p1", "sentence": PASSAGE, "page_number": 1, "section": "Architecture"}]
    return grounding.verify(_raw(answer, quote), answer, evidence, "How does Mixtral route tokens?")


def test_the_adversarial_set_has_at_least_forty_cases_half_supported_half_not():
    cases = DATA["cases"]
    assert len(cases) >= 40 and sum(c["supported"] for c in cases) == len(cases) // 2
    assert {c["kind"] for c in cases if not c["supported"]} >= {"negation", "antonym", "entity_swap", "unsupported_content", "contradiction", "number_or_scope"}


def test_at_least_ninety_percent_of_supported_answers_are_accepted_and_of_unsupported_ones_rejected():
    report = answer_grounding.evaluate_claims()
    assert report["supported_accepted"] >= 0.90 and report["unsupported_rejected"] >= 0.90, report


@pytest.mark.parametrize("answer,reason", [("Mixtral does not route every token to two of its eight experts.", "polarity"), ("Mixtral routes every token to all of its eight experts at each layer.", "all"),
                                           ("Mixtral routes every token to two of its eight experts and was invented by Google engineers.", "")])
def test_flipped_negation_a_count_or_an_added_claim_is_not_accepted_even_with_a_valid_citation(answer, reason):
    with pytest.raises(ProviderError) as info:
        _verify(answer)
    assert info.value.kind == "ungrounded" and "claim" in str(info.value)


def test_a_supported_paraphrase_still_verifies_with_its_exact_citation():
    citations = _verify("At each layer Mixtral sends each token to two of its eight experts.")
    assert citations and citations[0]["passage_id"] == "p1" and citations[0]["sentence"] == PASSAGE


def test_the_earlier_checks_still_apply_in_front_of_the_claim_check():
    with pytest.raises(ProviderError, match="not in that passage"):
        _verify("Mixtral routes every token to two of its eight experts.", quote="routes every token to three of its experts")
    with pytest.raises(ProviderError, match="which no cited passage supports"):
        _verify("Mixtral routes every token to two of its 64 experts at each layer.")


def test_questions_and_short_sentences_are_not_claims_and_the_verifier_says_what_it_is_not():
    assert claim_support.claims_of("Is that right? Yes. Mixtral routes every token to two of its eight experts at each layer.") == ["Mixtral routes every token to two of its eight experts at each layer."]
    assert "NOT SEMANTIC ENTAILMENT" in claim_support.__doc__ and "RULE-BASED" in claim_support.__doc__


def test_an_acronym_is_accepted_only_when_the_passages_name_what_it_stands_for():
    passage = ["Grouped-query attention shares each key and value head among a group of query heads."]
    assert not claim_support.check("GQA shares one key and value head among a group of query heads.", passage)
    assert claim_support.check("MQA shares one key and value head among a group of query heads.", passage)


# A count must be backed by a stated count of the same thing: "GQA uses 6 heads" was accepted because the passage happened to contain a 6 (of decoder layers), and a two-term claim was not checked at all.
HEADS = ["GQA uses 8 key-value heads and 6 decoder layers."]


def _gqa_verify(answer, quote="GQA uses 8 key-value heads and 6 decoder layers"):
    evidence = [{"passage_id": "p1", "sentence": HEADS[0], "page_number": 1, "section": "Method"}]
    return grounding.verify(json.dumps({"answer": answer, "citations": [{"passage_id": "p1", "quote": quote}]}), answer, evidence, "How many heads does GQA use?")


def test_a_number_stated_for_another_noun_does_not_support_a_short_claim():
    verdict = claim_support.assess("GQA uses 6 heads.", HEADS)
    assert verdict and verdict[0]["verdict"] == "insufficient_evidence" and "decoder layer" in verdict[0]["reason"]
    with pytest.raises(ProviderError, match="insufficient_evidence"):
        _gqa_verify("GQA uses 6 heads.")


@pytest.mark.parametrize("claim", ["GQA uses 8 key-value heads.", "GQA uses eight key-value heads.", "GQA uses 6 decoder layers.", "GQA uses 8 heads."])
def test_correct_short_quantitative_claims_pass(claim):
    assert claim_support.assess(claim, HEADS)[0]["verdict"] == "supported"
    assert _gqa_verify(claim)[0]["passage_id"] == "p1"


@pytest.mark.parametrize("claim,verdict", [
    ("GQA uses 6 key-value heads.", "contradicted"),  # the same counted thing with another value
    ("GQA uses 12 decoder layers.", "contradicted"),
    ("GQA uses 8 query heads.", "insufficient_evidence"),  # the passage counts key-value heads, not query heads: ambiguous, not a contradiction
    ("GQA uses 7 layers.", "insufficient_evidence"),
    ("GQA uses 8 attention blocks.", "insufficient_evidence"),  # 8 is stated, for something else
    ("GQA uses 4 experts.", "insufficient_evidence"),  # nothing of the kind is counted
])
def test_unrelated_or_ambiguous_quantities_do_not_support_the_claim(claim, verdict):
    assert claim_support.assess(claim, HEADS)[0]["verdict"] == verdict


def test_short_sentences_without_a_number_stay_out_of_the_claims():
    assert claim_support.claims_of("GQA helps. Yes.") == []
    assert claim_support.claims_of("GQA uses 6 heads.") == ["GQA uses 6 heads."]


def test_quantities_are_bound_to_the_noun_phrase_they_count():
    assert claim_support.quantity_phrases(HEADS[0]) == [(8.0, "eq", "head", ("key-value",)), (6.0, "eq", "layer", ("decoder",))]
    assert claim_support.quantity_phrases("Training used a batch size of 512 on 64 GPUs.") == [(512.0, "eq", "size", ("batch",)), (64.0, "eq", "gpu", ())]
    assert claim_support.quantity_phrases("Mixtral sends each token to two of its eight experts.") == [(8.0, "eq", "expert", ())]  # 'two of' counts the experts too, but names no noun of its own
    assert claim_support.quantity_phrases("Mistral 7B uses sliding windows.") == []  # a size after a name is part of the name


def test_the_verifier_accepts_a_number_restated_in_another_notation():
    evidence = [{"passage_id": "p1", "sentence": "The base model was pretrained for 1,500,000 steps on the corpus.", "page_number": 1, "section": "Training"}]
    answer = "The base model was pretrained for 1.5 million steps on the corpus."
    raw = json.dumps({"answer": answer, "citations": [{"passage_id": "p1", "quote": "pretrained for 1,500,000 steps"}]})
    assert grounding.verify(raw, answer, evidence, "How long was it trained?")
    wrong = "The base model was pretrained for 2.5 million steps on the corpus."
    with pytest.raises(ProviderError, match="2.5"):
        grounding.verify(json.dumps({"answer": wrong, "citations": [{"passage_id": "p1", "quote": "pretrained for 1,500,000 steps"}]}), wrong, evidence, "How long was it trained?")


def test_existing_provisional_claim_sets_gain_no_false_acceptance():
    report = answer_grounding.evaluate_claims()
    assert report["unsupported_rejected"] == 1.0 and report["supported_accepted"] >= 22 / 23  # measured before this change: all 23 unsupported rejected, 22 of 23 supported accepted
