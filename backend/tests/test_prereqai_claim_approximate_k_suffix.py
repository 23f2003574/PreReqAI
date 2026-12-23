"""A k suffix is approximate (24 Dec 2026 audit task 10): papers write 32k for a context of 32,768 tokens, so a claim of "32k tokens" was contradicted by "32768 tokens" and a model answer
saying 32k was refused as ungrounded. A k-suffixed value now stands for anything from n x 1000 to n x 1024; 8k is still not 32,768, and a plain number stays exact."""
import json

import pytest

from backend.tutor import claim_support, grounding
from backend.tutor.claim_support import CONTRADICTED, SUPPORTED, assess
from backend.tutor.tutor_provider import ProviderError

pytestmark = pytest.mark.prereqai


def verdict(claim, passage):
    return assess(claim, [passage])[0]["verdict"]


@pytest.mark.parametrize("claim,passage", [("The model has a context length of 32k tokens.", "The model has a context length of 32768 tokens."),
                                           ("The model has a context length of 4k tokens.", "The model has a context length of 4096 tokens."),
                                           ("The model has a context length of 4k tokens.", "The model has a context length of 4000 tokens."),
                                           ("The vocabulary has 32k tokens.", "The vocabulary has 32000 tokens.")])
def test_a_k_value_names_its_binary_and_decimal_readings(claim, passage):
    assert verdict(claim, passage) == SUPPORTED


@pytest.mark.parametrize("claim,passage", [("The model has a context length of 8k tokens.", "The model has a context length of 32768 tokens."),
                                           ("The model has a context length of 4k tokens.", "The model has a context length of 4200 tokens."),
                                           ("The model has a context length of 32 thousand tokens.", "The model has a context length of 32768 tokens."),
                                           ("The model has a context length of 33000 tokens.", "The model has a context length of 32k tokens.")])
def test_other_values_are_still_contradicted(claim, passage):
    assert verdict(claim, passage) == CONTRADICTED


def test_a_stated_k_value_does_not_contradict_its_binary_reading():
    assert verdict("The model has a context length of 32768 tokens.", "The model has a context length of 32k tokens.") != CONTRADICTED


def test_same_number():
    assert claim_support.same_number(claim_support.Kilo(32000), True, 32768) and not claim_support.same_number(claim_support.Kilo(8000), True, 32768)
    assert not claim_support.same_number(32000, False, 32768) and claim_support.same_number(32768, False, 32768)


EVIDENCE = [{"passage_id": "p-1", "sentence": "Mixtral is trained with a context_len of 32768 tokens.", "page_number": 3, "section": "Architecture"}]


def raw():
    return json.dumps({"citations": [{"passage_id": "p-1", "quote": "a context_len of 32768 tokens"}]})


def test_a_model_answer_may_write_the_cited_number_with_a_k_suffix():
    assert grounding.verify(raw(), "Mixtral is trained with a context_len of 32k tokens.", EVIDENCE)[0]["passage_id"] == "p-1"


def test_a_model_answer_with_another_k_value_is_still_ungrounded():
    with pytest.raises(ProviderError):
        grounding.verify(raw(), "Mixtral is trained with a context_len of 8k tokens.", EVIDENCE)
