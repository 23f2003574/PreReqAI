"""Licences form a closed family (audit 26 Dec 2026): "Mixtral is released under the MIT license." against "... under the Apache 2.0 license." was only insufficient. One named
licence against another is a contradiction, a version of the same licence backs the claim, and a dataset's licence is never compared with a model's."""
import pytest

from backend.tutor.claim_support import assess

pytestmark = pytest.mark.prereqai
MIXTRAL = "We release Mixtral 8x7B under the Apache 2.0 license."


def _verdict(claim, passage):
    return assess(claim, [passage])[0]["verdict"]


@pytest.mark.parametrize("claim, passage", [
    ("Mixtral is released under the MIT license.", MIXTRAL),
    ("Mixtral is released under the BSD license.", "Both models are released under the Apache 2.0 license."),
    ("The code is licensed under the GPL.", "Our code is released under the MIT license."),
    ("The model is licensed under GPL-3.0.", "The model is licensed under LGPL."),
])
def test_a_different_licence_is_contradicted(claim, passage):
    assert _verdict(claim, passage) == "contradicted"


@pytest.mark.parametrize("claim, passage", [
    ("Mixtral is released under the Apache license.", MIXTRAL),
    ("The weights are licensed under Apache 2.0.", "The model weights are released under the Apache 2.0 license."),
])
def test_the_same_licence_with_or_without_its_version_is_supported(claim, passage):
    assert _verdict(claim, passage) == "supported"


@pytest.mark.parametrize("claim, passage", [
    ("The dataset is released under the CC-BY license.", "Both models are released under the Apache 2.0 license."),
    ("The dataset is released under the CC-BY license.", "The model is released under the Apache 2.0 license."),
    ("The dataset is available under a CC BY-SA 4.0 license.", "The dataset is released under the Creative Commons license."),
])
def test_different_subjects_or_one_licence_family_member_are_not_contradicted(claim, passage):
    assert _verdict(claim, passage) != "contradicted"


def test_other_families_are_unchanged():
    assert _verdict("The model uses the Adam optimizer.", "We use the AdamW optimizer.") != "contradicted"
