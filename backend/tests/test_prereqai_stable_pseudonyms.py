"""One learner keeps one pseudonym across exports (an installation key, never written to a file); merged exports count that learner once; `real` provenance needs a recorded consent, not only a label."""
import json

import pytest

from backend.prereqai_eval import predictive as p

pytestmark = pytest.mark.prereqai
PROFILE = {"quiz": {"Softmax:1": {"concept": "Softmax", "graded_attempts": 2, "graded_correct": 1, "graded_history": ["1m@2026-12-01T10:00:00Z", "0m@2026-12-02T10:00:00Z"]}}}
CONSENT = {"statement": "learners agreed to research use", "recorded_on": "2026-12-01"}


@pytest.fixture(autouse=True)
def key_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_EXPORT_KEY_DIR", str(tmp_path / "keys"))


def export(*names, **kw):
    return p.export_documents([(n, PROFILE) for n in names], **kw)


def test_the_same_learner_has_the_same_pseudonym_in_every_export_and_different_learners_differ():
    first, second = export("alice"), export("alice")
    assert {e["learner"] for e in first["events"]} == {e["learner"] for e in second["events"]} and first["export"]["key_id"] == second["export"]["key_id"]
    assert len({e["learner"] for e in export("alice", "bob")["events"]}) == 2


def test_no_plaintext_name_and_no_key_in_the_export_and_the_key_file_is_private(tmp_path):
    text = json.dumps(export("alice-smith"))
    key = p.installation_key()
    assert "alice-smith" not in text and key not in text and (tmp_path / "keys" / "export-key").stat().st_mode & 0o077 == 0


def test_merging_two_exports_of_one_learner_counts_that_learner_and_each_answer_once():
    merged = p.merge([export("alice"), export("alice")])
    assert len({e["learner"] for e in merged["events"]}) == 1 and len(merged["events"]) == len(export("alice")["events"])
    report = p.evaluate(merged)
    assert report["learners"] == 1


def test_exports_under_a_chosen_salt_or_other_installation_stay_separate(tmp_path, monkeypatch):
    assert len({e["learner"] for e in p.merge([export("alice", salt="s1"), export("alice", salt="s1")])["events"]}) == 2  # no shared key id: not assumed to be the same people
    first = export("alice")
    monkeypatch.setenv("PREREQAI_EXPORT_KEY_DIR", str(tmp_path / "other"))
    assert {e["learner"] for e in first["events"]}.isdisjoint(e["learner"] for e in export("alice")["events"])


def test_real_provenance_needs_a_recorded_consent():
    for consent in (None, {}, {"statement": "ok", "recorded_on": "2026-12-01"}, {"statement": "learners agreed to research use", "recorded_on": "yesterday"}):
        with pytest.raises(p.LogError):
            export("alice", provenance="real", provenance_evidence="pilot", consent=consent)
    assert export("alice", provenance="real", provenance_evidence="pilot", consent=CONSENT)["consent"] == CONSENT


def test_a_real_log_without_consent_is_never_called_validated_on_real_learners():
    log = p.simulate(learners=40, answers=12)
    assert p.evaluate({**log, "provenance": "real", "provenance_evidence": "study"})["validated_on_real_learners"] is False
    assert p.evaluate({**log, "provenance": "real", "provenance_evidence": "study", "consent": CONSENT})["validated_on_real_learners"] is True


def test_the_exported_log_round_trips_through_validation_and_evaluation():
    assert p.evaluate(export("alice", "bob"))["learners"] == 2
