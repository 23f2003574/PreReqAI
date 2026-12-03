import logging
import math

from backend.models import (
    Paper,
    LearningStep,
)


logger = logging.getLogger("prereqai.planner")


class PrerequisiteLearningPlanner:
    """
    Generates a deterministic learning plan
    from the detected missing prerequisites.
    """

    STUDY_ORDER = {

        "Linear Algebra": 1,
        "Probability": 2,
        "Information Theory": 2.5,
        "Calculus": 3,
        "Statistics": 3.5,
        "Optimization": 3.8,
        "Graphs": 4,
        "Stochastic Processes": 4.5,
        "Neural Networks": 5,
        "Attention": 7,
        "Self-Attention": 8,
        "Multi-Head Attention": 9,
        "Transformer": 10,
        "Markov Decision Process": 11,
    }

    STUDY_TIME = {

        "Linear Algebra": 12,
        "Probability": 10,
        "Information Theory": 8,
        "Calculus": 10,
        "Statistics": 10,
        "Optimization": 8,
        "Graphs": 8,
        "Stochastic Processes": 10,
        "Neural Networks": 15,
        "Attention": 8,
        "Self-Attention": 6,
        "Multi-Head Attention": 6,
        "Transformer": 10,
        "Markov Decision Process": 8,
    }

    FALLBACK_HOURS = 5

    @classmethod
    def _hours(cls, concept):
        """Study hours for a concept: the curated value when it is a finite positive number, otherwise the logged fallback."""
        hours = cls.STUDY_TIME.get(concept, cls.FALLBACK_HOURS)
        if isinstance(hours, bool) or not isinstance(hours, (int, float)) or not math.isfinite(hours) or hours <= 0:
            logger.warning("invalid study hours %r for %s: using the fallback of %s", hours, concept, cls.FALLBACK_HOURS)
            return cls.FALLBACK_HOURS
        return hours

    @staticmethod
    def _needs():
        """{concept: [prerequisites]}: the prerequisite rules plus what the foundational subjects themselves build on."""
        from backend.adaptive_plan import SUBJECT_NEEDS
        from backend.prerequisites.prerequisite_detector import PrerequisiteDetector

        return {**{name: list(values) for name, values in SUBJECT_NEEDS.items()}, **{name: list(values) for name, values in PrerequisiteDetector.PREREQUISITE_RULES.items()}}

    @classmethod
    def _closure(cls, name, needs):
        found, pending = set(), list(needs.get(name, ()))
        while pending:
            item = pending.pop()
            if item not in found and item != name:
                found.add(item)
                pending.extend(needs.get(item, ()))
        return found

    @classmethod
    def _depth(cls, name, needs, seen=()):
        """How many prerequisite steps lie below a concept in the graph (0 for one that builds on nothing)."""
        below = [n for n in needs.get(name, ()) if n not in seen and n != name]
        return 1 + max((cls._depth(n, needs, (*seen, name)) for n in below), default=-1)

    @classmethod
    def _hours_and_source(cls, name, needs):
        """(hours, source): the curated STUDY_TIME entry; else the hours of the concept's curated study link; else a stated estimate of FALLBACK_HOURS plus 1.5 per level of depth in the graph (at most 9)."""
        curated = cls.STUDY_TIME.get(name)
        if isinstance(curated, (int, float)) and not isinstance(curated, bool) and math.isfinite(curated) and curated > 0:
            return curated, "curated"
        if name in cls.STUDY_TIME:
            logger.warning("invalid study hours %r for %s: using the fallback of %s", curated, name, cls.FALLBACK_HOURS)
            return cls.FALLBACK_HOURS, "estimated"
        from backend.concepts.concept_registry import ConceptRegistry
        from backend.resources.learning_resource_recommender import LearningResourceRecommender

        resource = LearningResourceRecommender.for_concept(name)
        if resource is not None and isinstance(resource[3], (int, float)) and resource[3] > 0:
            return resource[3], "resource"
        if name not in {c.name for c in ConceptRegistry(custom=True).all()}:
            logger.warning("study plan uses fallback order and hours for concepts without a curated entry: %s", name)  # not a concept PreReqAI knows: a placeholder, loudly
            return cls.FALLBACK_HOURS, "estimated"
        return min(9.0, cls.FALLBACK_HOURS + 1.5 * cls._depth(name, needs)), "estimated"

    def generate(
        self,
        paper: Paper,
    ) -> Paper:

        paper.learning_plan.clear()

        missing = [

            prerequisite

            for prerequisite in paper.missing_prerequisites

            if not prerequisite.satisfied
        ]

        # A concept listed twice is one thing to study: keep its first entry so its hours are not counted twice.
        missing = list({prerequisite.concept: prerequisite for prerequisite in reversed(missing)}.values())[::-1]

        needs = self._needs()
        plan_names = {p.concept for p in missing}
        closure = {name: self._closure(name, needs) & plan_names - {name} for name in plan_names}
        key = {name: (self.STUDY_ORDER.get(name, 12 + self._depth(name, needs)), name) for name in plan_names}
        ordered: list = []
        placed: set = set()
        while len(ordered) < len(plan_names):  # a topological order: a step comes after every step of this plan it builds on; the curated order (then the depth in the graph, then the name) breaks ties
            ready = [name for name in plan_names - placed if closure[name] <= placed]
            name = min(ready or plan_names - placed, key=lambda n: key[n])  # a dependency cycle cannot happen in a validated graph; if one did, the plan still completes
            ordered.append(name)
            placed.add(name)
        by_name = {p.concept: p for p in missing}
        for index, name in enumerate(ordered, start=1):
            hours, source = self._hours_and_source(name, needs)
            paper.learning_plan.append(LearningStep(order=index, concept=by_name[name].concept, estimated_hours=hours, hours_source=source, after=sorted(closure[name], key=lambda n: ordered.index(n))))
        estimated = sorted(n for n in ordered if self._hours_and_source(n, needs)[1] == "estimated")
        if estimated:
            logger.info("study hours are graph-depth estimates, not curated figures, for: %s", ", ".join(estimated))

        return paper
