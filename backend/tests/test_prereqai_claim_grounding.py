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
