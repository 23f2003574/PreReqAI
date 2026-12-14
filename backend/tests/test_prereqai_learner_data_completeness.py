""""My data" covers the same things in both directions: what erase_data deletes is in export_data, and erase_data counts every kind it deletes. Before 14 Dec 2026 erasing removed consent
records, open review servings and question flags without saying so (no count), and the export left the open review servings out."""
from datetime import datetime, timezone

import pytest

from backend import account_data, learner_consent, learner_profile, question_flags, review_servings

pytestmark = pytest.mark.prereqai


@pytest.fixture
def directory(tmp_path, monkeypatch):
    for name in ("PREREQAI_API_TOKENS", "PREREQAI_API_TOKEN", "PREREQAI_REQUIRE_AUTH"):
        monkeypatch.delenv(name, raising=False)
    for name, folder in (("PREREQAI_SESSION_DIR", "s"), ("PREREQAI_PROFILE_DIR", "p"), ("PREREQAI_ANALYSIS_CACHE_DIR", "c"), ("PREREQAI_JOBS_DIR", "j")):
        monkeypatch.setenv(name, str(tmp_path / folder))
    (tmp_path / "p").mkdir(mode=0o700)
    folder = learner_profile.configured_directory()
    learner_profile.save(learner_profile.profile_path(folder, "main"), ["Calculus"], [], {})
    return folder


def test_open_review_servings_are_exported(directory):
    review_servings.open_serving(directory, "main", "Attention:1", ["Option A", "Option B"], datetime(2026, 12, 14, tzinfo=timezone.utc))
    body = account_data.export_data()
    (entry,) = body["review_servings"]
    assert entry["learner"] == "main" and entry["servings"][0]["question_id"] == "Attention:1" and entry["servings"][0]["options"] == ["Option A", "Option B"]
    assert "answer" not in str(entry) and body["truncated"] == []


def test_erasure_counts_consents_servings_and_flags(directory):
    review_servings.open_serving(directory, "main", "Attention:1", ["Option A", "Option B"], datetime.now(timezone.utc))
    learner_consent.grant(directory, "main", "I agree that my graded quiz answers may be exported as a pseudonymised attempt log for research.")
    try:
        question_flags.flag("Attention:1", next(iter(question_flags.KINDS)), "unclear wording")
    except question_flags.FlagError:
        pytest.skip("the question bank has no Attention:1 in this build")
    counts = account_data.erase_data()
    assert counts["profiles"] == 1 and counts["consents"] == 1 and counts["review_servings"] == 1 and counts["question_flags"] == 1
    assert account_data.export_data()["review_servings"] == [] and account_data.erase_data()["consents"] == 0
