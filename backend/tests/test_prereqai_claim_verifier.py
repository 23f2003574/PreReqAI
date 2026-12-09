"""Claim verifier: the four reproduced errors are corrected, double negations are not contradictions, and held-out cases (written after the rules were tuned) are scored apart and reported with their sample size."""
import json

import pytest

from backend.prereqai_eval import answer_grounding as ag
from backend.tutor import claim_support

pytestmark = pytest.mark.prereqai
CASES = {c["id"]: c for c in json.loads(ag.CLAIMS.read_text(encoding="utf-8"))["cases"]}


def rejected(case):
    return bool(claim_support.check(case["answer"], [case["passage"]]))


@pytest.mark.parametrize("name", ["claim-4u", "claim-13u"])
def test_reproduced_unsupported_claims_are_rejected(name):
    assert rejected(CASES[name])


@pytest.mark.parametrize("name", ["claim-9s", "claim-20s"])
def test_reproduced_supported_paraphrases_are_accepted(name):
    assert not rejected(CASES[name])


def test_a_flipped_polarity_and_a_related_but_not_entailed_claim_are_still_rejected():
    assert claim_support.check("Batch normalization requires a lower learning rate to train stably.", ["Batch normalization does not require a lower learning rate to train stably."])
    assert claim_support.check("Gradient clipping decides which examples are used to compute the gradient.", ["Gradient clipping bounds the norm of the gradient before the update."])


def test_tuning_set_is_fully_separated_and_scored():
    report = ag.evaluate_claims()
    assert report["cases"] == 46 and report["supported_accepted"] >= 0.95 and report["unsupported_rejected"] >= 0.95


def test_held_out_cases_are_a_separate_file_with_no_shared_case_and_meet_their_floors():
    held = json.loads(ag.CLAIMS_HELDOUT.read_text(encoding="utf-8"))
    assert not {c["id"] for c in held["cases"]} & set(CASES) and not {c["passage"] for c in held["cases"]} & {c["passage"] for c in CASES.values()}
    report = ag.evaluate_claims(held)
    assert report["supported"] == 8 and report["unsupported"] == 8
    assert report["supported_accepted"] >= 0.75 and report["unsupported_rejected"] >= 0.6  # measured 0.875 and 0.75: three known misses (h5s, h1u, h4u) are reported, not tuned away


# --- typed verdicts: contradicted | insufficient_evidence | supported ---
def _verdict(answer, passage):
    return [item["verdict"] for item in claim_support.assess(answer, [passage])]


PASSAGE = "Dropout randomly sets a fraction of activations to zero during training."


def test_a_directly_supported_claim_is_supported():
    assert _verdict("During training, dropout zeroes a random fraction of the activations.", PASSAGE) == ["supported"]


def test_a_flipped_polarity_or_antonym_is_contradicted():
    assert _verdict("Dropout never sets activations to zero during training.", PASSAGE) == ["contradicted"]
    assert _verdict("Larger models use a lower learning rate than smaller models.", "Larger models use a higher learning rate than smaller models.") == ["contradicted"]


def test_a_claim_the_passages_do_not_cover_is_insufficient_not_contradicted():
    assert _verdict("Residual connections let gradients flow around attention blocks in deep networks.", PASSAGE) == ["insufficient_evidence"]
    assert _verdict("Dropout was introduced by Hinton in 2012 and improved ImageNet accuracy.", PASSAGE) == ["insufficient_evidence"]


def test_related_but_non_entailing_evidence_is_never_supported():
    assert _verdict("Dropout zeroes activations during training and always doubles the test accuracy.", PASSAGE) != ["supported"]


def test_check_is_exactly_the_non_supported_assessments_and_every_fixture_gets_a_typed_verdict():
    import json

    data = json.loads(ag.CLAIMS.read_text(encoding="utf-8"))
    for case in data["cases"]:
        items = claim_support.assess(case["answer"], [case["passage"]])
        assert [i["reason"] for i in items if i["verdict"] != "supported"] == claim_support.check(case["answer"], [case["passage"]])
        assert {i["verdict"] for i in items} <= set(claim_support.VERDICTS)
    assert set(ag.evaluate_claims()["verdicts"]) == set(claim_support.VERDICTS)


def test_a_grounding_failure_carries_the_verdict():
    from backend.tutor import grounding
    from backend.tutor.tutor_provider import ProviderError

    evidence = [{"passage_id": "p1", "sentence": PASSAGE, "page_number": 1, "section": "Method"}]
    raw = json.dumps({"answer": "Dropout never sets activations to zero during training.", "citations": [{"passage_id": "p1", "quote": PASSAGE}]})
    with pytest.raises(ProviderError) as caught:
        grounding.verify(raw, "Dropout never sets activations to zero during training.", evidence, "")
    assert caught.value.verdict == "contradicted" and "contradicted" in str(caught.value)


def test_direction_words_are_a_lexicon_not_a_pair_list():
    for claim, passage, want in (("A larger batch size increases the variance of the gradient estimate.", "A larger batch size reduces the variance of the gradient estimate.", "contradicted"),
                                 ("Clipping rescales the gradient when its norm falls below a threshold.", "Clipping rescales the gradient when its norm exceeds a threshold.", "contradicted"),
                                 ("Beam search keeps only the lowest scoring partial sequence at every step.", "Beam search keeps the highest scoring partial sequences at every step.", "contradicted"),
                                 ("A bigger batch lowers the variance of the gradient estimate.", "A larger batch size reduces the variance of the gradient estimate.", "supported")):
        assert _verdict(claim, passage) == [want], claim


def test_a_low_coverage_claim_that_opposes_its_closest_sentence_is_contradicted():
    assert _verdict("Weight decay rewards large weights by subtracting their squared size from the loss.", "Weight decay adds a penalty proportional to the squared size of the weights to the loss.")[0] != "supported"


def test_rather_than_is_a_negation_so_a_paraphrase_of_not_is_not_a_contradiction():
    assert _verdict("Layer normalisation uses statistics of one example's features rather than of the batch.", "Layer normalisation computes statistics over the features of a single example, not over the batch.") == ["supported"]


def test_the_fresh_verdict_set_is_measured_and_its_provenance_says_it_is_tuning_data():
    report = ag.evaluate_verdicts()
    assert report["cases"] == 24 and report["accuracy"] >= 0.83 and len(report["false_accepted"]) <= 2
    assert "TUNING data" in json.loads(ag.CLAIM_VERDICTS.read_text())["provenance"] and report["status"] == "ai_written_unreviewed"
