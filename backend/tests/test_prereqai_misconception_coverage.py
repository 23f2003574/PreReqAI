"""Every registry concept has at least two distinct misconception records, each with a remediation, marked AI-written and unreviewed (no human review is claimed)."""
import pytest

from backend.concepts.concept_registry import ConceptRegistry
from backend.tutor import misconceptions

pytestmark = pytest.mark.prereqai


def test_every_registered_concept_has_two_distinct_records_with_a_remediation():
    for concept in ConceptRegistry().all():
        rows = misconceptions.BY_CONCEPT.get(concept.name, [])
        assert len(rows) >= 2, concept.name
        assert len({misconceptions._norm(r["text"]) for r in rows}) == len(rows) and all(r["remediation"].strip() for r in rows), concept.name


def test_no_text_or_remediation_is_shared_between_concepts_and_none_is_marked_reviewed():
    texts = [misconceptions._norm(r["text"]) for r in misconceptions.RECORDS]
    corrections = [r["remediation"] for r in misconceptions.RECORDS]
    assert len(texts) == len(set(texts)) and len(corrections) == len(set(corrections))
    assert all(r["reviewed"] is False and "AI" in r["provenance"] and "not human-reviewed" in r["provenance"] for r in misconceptions.RECORDS)
