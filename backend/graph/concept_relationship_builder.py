from backend.models import (
    Paper,
    GraphEdge,
)


def _rules():
    """{concept: [prerequisites]} of the one prerequisite graph (prerequisites/prerequisite_graph.json, merged by PrerequisiteDetector.PREREQUISITE_RULES) plus the prerequisites the learner
    confirmed for their own concepts: the same edges the plan, the prerequisite tree and study_paths use."""
    from backend import custom_concepts
    from backend.prerequisites.prerequisite_detector import PrerequisiteDetector

    return {**PrerequisiteDetector.PREREQUISITE_RULES, **custom_concepts.confirmed_rules()}


def _reachable(rules, start):
    """The concepts `start` needs, directly or through others, nearest first (breadth-first, in the table's order); a cycle cannot loop."""
    found: list = []
    pending = list(rules.get(start, ()))
    while pending:
        item = pending.pop(0)
        if item != start and item not in found:
            found.append(item)
            pending.extend(rules.get(item, ()))
    return found


class ConceptRelationshipBuilder:
    """
    Builds deterministic prerequisite relationships between the concepts a paper
    mentions from the one prerequisite graph the study plan uses.

    Before 19 Dec 2026 this class kept a second, hand-written table of 40 edges; 29 of them were not in the plan's graph, so `learning_paths` and `study_paths` disagreed
    (a Transformer's learning path listed a feed-forward network while its study path needed Attention and Linear Algebra). The table is gone: each of those edges was
    reviewed and either merged into prerequisite_graph.json (provisional) or rejected there with a reason (`relationship_edge_review`).
    """

    @classmethod
    def relationships(cls):
        """{concept: [concepts it needs]} restricted to registry concepts: the concept-to-concept view of the prerequisite graph."""
        from backend.concepts.concept_registry import ConceptRegistry

        names = {concept.name for concept in ConceptRegistry().all()}
        view = {name: [need for need in needs if need in names] for name, needs in _rules().items() if name in names}
        return {name: needs for name, needs in view.items() if needs}

    def build(
        self,
        paper: Paper,
    ) -> Paper:

        rules = _rules()
        existing = [concept.name for concept in paper.concepts]
        present = set(existing)
        seen = {(edge.source, edge.target) for edge in paper.knowledge_graph.edges if edge.relationship == "depends_on"}

        for concept_name in existing:

            # A detected concept depends on every detected concept it needs, also through concepts the paper does not mention
            # (Q-Learning needs the Bellman equation through the value function), so a learning path lists what the study path lists.
            for dependency in _reachable(rules, concept_name):

                if dependency not in present or (f"concept:{concept_name}", f"concept:{dependency}") in seen:
                    continue

                seen.add((f"concept:{concept_name}", f"concept:{dependency}"))

                paper.knowledge_graph.add_edge(

                    GraphEdge(
                        source=f"concept:{concept_name}",
                        target=f"concept:{dependency}",
                        relationship="depends_on",
                    )
                )

        return paper
