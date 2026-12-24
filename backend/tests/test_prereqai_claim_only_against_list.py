""""only X" against "X and Y" (audit 26 Dec 2026): "The method is only evaluated on summarization." against "The method is evaluated on summarization and dialogue." was only
insufficient. The passage lists more objects for the same verb, so the restriction is contradicted. A passage naming X alone leaves "only X" open, and the "only two experts"
count is unchanged."""
import pytest

from backend.tutor.claim_support import _only_list_clash, assess

pytestmark = pytest.mark.prereqai
LISTED = "The method is evaluated on summarization and dialogue."


def _verdict(claim, passage):
    return assess(claim, [passage])[0]["verdict"]


@pytest.mark.parametrize("claim, passage", [
    ("The method is only evaluated on summarization.", LISTED),
    ("The method is evaluated only on summarization.", "We evaluate the method on summarization, dialogue and translation."),
])
def test_only_one_of_the_listed_objects_is_contradicted(claim, passage):
    assert _verdict(claim, passage) == "contradicted"


def test_the_passage_naming_only_that_object_leaves_it_open():
    assert _verdict("The method is only evaluated on summarization.", "The method is evaluated on summarization.") == "insufficient_evidence"


@pytest.mark.parametrize("claim, passage", [
    ("The method is only evaluated on summarization and dialogue.", LISTED),  # the claim lists both
    ("The method is only trained on summarization.", LISTED),  # another verb
    ("The method is only evaluated on summarization.", "The method is evaluated on summarization or dialogue."),  # a choice, not a list
])
def test_no_clash_without_a_list_for_the_same_verb(claim, passage):
    assert _only_list_clash(claim, passage) is None


def test_the_only_two_experts_count_is_unchanged():
    assert _verdict("Only two experts are active per token.", "Each token is routed to 2 of the 8 experts.") == "insufficient_evidence"
