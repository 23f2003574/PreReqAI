"""Merging attempt logs keeps each log's own provenance; synthetic events can never contribute to a real-learner claim."""
import pytest

from backend.prereqai_eval import predictive as p

pytestmark = pytest.mark.prereqai


def _real(learners=30, answers=12, seed=1, evidence="consented export"):
    log = p.simulate(learners=learners, answers=answers, seed=seed)
    log["provenance"], log["provenance_evidence"] = "real", evidence
    log["consent"] = {"statement": "learners agreed to research use", "recorded_on": "2026-12-01"}
    return log


def test_two_real_learners_plus_simulated_events_is_not_real():
    tiny = _real(learners=2, answers=4)
    merged = p.merge([tiny, p.simulate(learners=40, answers=12, seed=3)])
    report = p.evaluate(merged)
    assert report["validated_on_real_learners"] is False and report["provenance"] == "mixed"
    assert report["by_provenance"]["real"] == {"sources": 1, "learners": 2, "answers": 8}
    assert report["by_provenance"]["synthetic"]["answers"] == 480


def test_two_valid_real_logs_are_real_and_counted_separately():
    report = p.evaluate(p.merge([_real(seed=1), _real(seed=2)]))
    assert report["validated_on_real_learners"] is True and report["learners"] == 60
    assert report["by_provenance"] == {"real": {"sources": 2, "learners": 60, "answers": 720}}


def test_learner_ids_do_not_collide_across_logs():
    assert p.evaluate(p.merge([p.simulate(5, 6, seed=1), p.simulate(5, 6, seed=2)]))["learners"] == 10


def test_real_claim_without_evidence_or_with_unknown_metadata_is_not_real():
    for evidence in ("", "   "):
        assert p.evaluate(p.merge([_real(evidence=evidence)]))["validated_on_real_learners"] is False
    odd = _real()
    odd["provenance"] = "verified-real"
    report = p.evaluate(p.merge([odd, _real(seed=2)]))
    assert report["validated_on_real_learners"] is False and "unknown" in report["by_provenance"]


def test_a_single_unmerged_log_still_works():
    assert p.evaluate(_real())["validated_on_real_learners"] is True
    assert p.evaluate(p.simulate())["by_provenance"] == {"synthetic": {"sources": 1, "learners": 40, "answers": 480}}
