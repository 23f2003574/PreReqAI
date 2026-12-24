"""dis- and mis- opposites are checked (audit 24 Dec 2026): "GPT-4 judges agree with humans." against "GPT-4 judges disagree with humans." and "aligned" against "misaligned" were
SUPPORTED. Only listed bases count: most dis-/mis- words (discuss, distribution, missing) are no opposite of anything."""
import pytest

from backend.tutor.claim_support import _prefix_opposites, assess

pytestmark = pytest.mark.prereqai


def verdict(claim, passage):
    found = assess(claim, [passage])
    return found[0]["verdict"] if found else None


@pytest.mark.parametrize("claim, passage", [
    ("GPT-4 judges agree with humans.", "GPT-4 judges disagree with humans."),
    ("GPT-4 judges disagree with humans.", "GPT-4 judges agree with humans."),
    ("The policy is aligned with human preferences.", "The policy is misaligned with human preferences."),
    ("The two distributions are similar.", "The two distributions are dissimilar."),
    ("The test examples are classified by the reward model.", "The test examples are misclassified by the reward model."),
])
def test_a_dis_or_mis_opposite_is_contradicted(claim, passage):
    assert verdict(claim, passage) == "contradicted"


@pytest.mark.parametrize("word, base", [("disagree", "agree"), ("misaligned", "aligned"), ("dissimilar", "similar"), ("misclassified", "classified"), ("mis-specified", "specified")])
def test_listed_bases_are_read_as_opposites(word, base):
    assert _prefix_opposites(word) == base


@pytest.mark.parametrize("word", ["discuss", "discussed", "distribution", "display", "dispatch", "mission", "missing", "mistake", "discover", "dismiss", "distill"])
def test_other_dis_and_mis_words_are_not_opposites(word):
    assert _prefix_opposites(word) == ""


@pytest.mark.parametrize("claim, passage", [
    ("GPT-4 judges agree with humans.", "GPT-4 judges agree with humans."),
    ("The paper reports the distribution of rewards.", "The paper reports the tribution of rewards."),
    ("The missing values are imputed.", "The sing values are imputed."),
    ("GPT-4 judges agree with humans.", "Crowd workers disagree with humans."),
])
def test_no_false_contradiction(claim, passage):
    assert verdict(claim, passage) != "contradicted"


def test_the_existing_prefixes_are_unchanged():
    assert verdict("The policy is consistent.", "The policy is inconsistent.") == "contradicted"
    assert _prefix_opposites("unbiased") == "biased" and _prefix_opposites("unique") == ""
