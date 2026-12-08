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
