import pytest

from backend.concepts import candidate_terms as ct
from backend.prereqai_eval import candidate_eval


@pytest.mark.parametrize("a,b", [("news", "new"), ("physics", "physic"), ("bias", "bia"), ("basis", "basi"), ("series", "serie"), ("T5", "T6"), ("reward model", "reward function")])
def test_known_false_merges_stay_distinct(a, b):
    assert ct._norm(a) != ct._norm(b)


@pytest.mark.parametrize("a,b", [("analysis", "analyses"), ("Bayes rule", "Bayes' rules"), ("T5", "T-5"), ("matrix", "matrices"), ("policy", "policies"), ("loss function", "loss functions")])
def test_known_variants_meet(a, b):
    assert ct._norm(a) == ct._norm(b)


def test_the_declared_pair_set_has_zero_false_merges_and_no_missed_variants():
    report = candidate_eval.pair_evaluation()
    assert report["same_pairs"] >= 10 and report["distinct_pairs"] >= 15
    assert report["false_merges"] == [] and report["missed_variants"] == []


def test_a_weaker_normaliser_would_be_caught_by_the_pair_set():
    crude = lambda a, b: a.lower().rstrip("s") == b.lower().rstrip("s")  # noqa: E731
    assert candidate_eval.pair_evaluation(crude)["false_merges"]


def test_registry_mapping_keeps_the_phrase_and_evidence_and_changes_nothing():
    from backend.concepts.concept_registry import ConceptRegistry

    before = [(c.name, tuple(c.aliases)) for c in ConceptRegistry().all()]
    found = ct.map_to_registry("multi-head attention layers", "We stack multi-head attention layers.")
    assert found and all(m["phrase"] == "multi-head attention layers" and m["sentence"].startswith("We stack") for m in found)
    assert {m["relation"] for m in found} <= {"same_as", "contains", "contained_in"} and any(m["concept"] == "Attention" for m in found)
    assert before == [(c.name, tuple(c.aliases)) for c in ConceptRegistry().all()]


def test_a_registry_name_and_its_variants_map_as_same_and_are_not_candidates():
    known = ct._known_terms()
    assert not ct.accepts("Transformer", known) and not ct.accepts("transformers", known)
    assert ct.map_to_registry("transformers")[0]["relation"] == "same_as"


def test_unrelated_phrases_get_no_suggestion():
    assert ct.map_to_registry("zeta decay schedule") == []
