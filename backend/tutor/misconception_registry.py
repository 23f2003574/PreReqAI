"""The misconception texts the tutor and the diagnostic know for each concept, derived from the structured records of `misconceptions.py` (id, remediation, provenance: AI-written, not human-reviewed)."""
from .misconceptions import BY_CONCEPT

COMMON_MISCONCEPTIONS = {concept: [record["text"] for record in records] for concept, records in BY_CONCEPT.items()}
