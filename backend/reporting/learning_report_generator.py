import re

from backend.models import (
    Paper,
)

from backend.concepts import ConceptRegistry
from backend import math_plan
from backend.prerequisites import prerequisite_graph

from backend.graph import (
    LearningPathGenerator,
)


KNOWN_REASON = "Already known (reported by the learner)"  # same text as the platform's, which imports this module's package

_ALIASES = {concept.name: concept.aliases for concept in ConceptRegistry().all()}


def registry_aliases(name: str) -> tuple:
    return _ALIASES.get(name, ())


def _prerequisite_tree(paper: Paper) -> list:
    """One tree per concept of the paper: {concept, satisfied, studied, prerequisites: [...]}, each prerequisite expanded into
    what it needs in turn, so a reader sees the whole chain and not only the flat list. A concept that is already
    being expanded further up its own branch is not expanded again. `satisfied` is True for a prerequisite the learner
    already knows or the paper itself covers (as in missing_prerequisites); `studied` is True for a
    planned concept the learner has marked studied."""
    from backend.prerequisites.prerequisite_detector import PrerequisiteDetector

    rules = PrerequisiteDetector.PREREQUISITE_RULES
    studied = {item.concept for item in paper.study_progress if item.completed}
    satisfied = {item.concept for item in paper.missing_prerequisites if item.satisfied}

    def node(name, above):
        return {
            "concept": name,
            "satisfied": name in satisfied,
            "studied": name in studied,
            "prerequisites": [node(child, above | {name}) for child in rules.get(name, []) if child not in above | {name}],
        }

    return [node(concept.name, frozenset()) for concept in paper.concepts if rules.get(concept.name)]


from backend.prerequisites.prerequisite_paths import build_paths  # noqa: E402


class LearningReportGenerator:
    """
    Produces a user-facing learning report
    from the internal Paper Object Model.
    """

    def __init__(self):

        self.learning_path_generator = (
            LearningPathGenerator()
        )

    NOT_ANALYSED_LIMIT = 20  # the report names at most this many; `not_analysed_total` says how many were found
    NOT_ANALYSED_NOTE = ("These terms look like technical concepts the paper defines, but PreReqAI does not support them: they get no prerequisites "
                         "and are not part of the study plan. The analysis is therefore incomplete for them.")

    @classmethod
    def _not_analysed(cls, paper: Paper) -> list:
        """The paper's detected but unsupported terms, without duplicates (case-insensitive), in order of first appearance."""
        seen, terms = set(), []
        for term in getattr(paper, "unrecognised_terms", None) or []:
            if term.lower() not in seen:
                seen.add(term.lower())
                terms.append(term)
        return terms

    @staticmethod
    def _concept_evidence(paper: Paper) -> list:
        """Why each concept was detected, so the detection can be checked against the paper: how many times the
        paper mentions it (by name or alias, bibliography excluded) and whether that is a single passing mention.
        Most-mentioned first; ties keep the detection order. `passages` are the paper's own sentences about the concept, each with its
        page and section (see backend/evidence.py); empty for a concept with no quotable sentence."""
        from backend.evidence import build_evidence

        passages = build_evidence(paper)
        return [
            {
                "concept": concept.name,
                "domain": concept.domain,
                "occurrences": concept.occurrences,
                "mentioned_once": concept.occurrences == 1,
                "passages": passages.get(concept.name, []),
            }
            for concept in sorted(paper.concepts, key=lambda item: -item.occurrences)
        ]

    @staticmethod
    def _confidence(paper: Paper) -> dict:
        """How far the extraction can be trusted, signal by signal (see backend/extraction_confidence.py)."""
        from backend.extraction_confidence import assess

        return assess(paper)

    @staticmethod
    def _candidates(paper: Paper) -> list:
        """Terms the paper uses that the registry does not know, for the learner to confirm (see backend/concepts/candidate_terms.py); the registry plus the confirmed custom concepts are left out."""
        from backend.concepts.candidate_terms import find
        from backend.concepts.concept_registry import ConceptRegistry

        known = {term.lower() for concept in ConceptRegistry(custom=True).all() for term in (concept.name, *concept.aliases)}
        return find(paper, known)

    @staticmethod
    def _candidate_proposals(paper: Paper, candidates: list) -> list:
        """Prerequisites the paper itself states, with the quoted sentence, for its unconfirmed candidate terms; suggestions only (see backend/concepts/custom_prerequisites.py)."""
        from backend.concepts.custom_prerequisites import propose_for_candidates

        return propose_for_candidates(paper, candidates)

    @staticmethod
    def _custom_prerequisite_proposals(paper: Paper) -> list:
        """Prerequisites the paper states for the learner's confirmed custom concepts, quoted, for the learner to confirm (see backend/concepts/custom_prerequisites.py); never part of the plan."""
        from backend.concepts.custom_prerequisites import propose

        return propose(paper)

    @staticmethod
    def _plan_coverage(paper: Paper) -> list:
        """What became of every reported prerequisite: a study step, or "covered_by_paper" (the paper teaches it, so no study step is needed). Nothing is left out silently."""
        steps = {step.concept for step in paper.learning_plan}
        missing = {item.concept: item for item in paper.missing_prerequisites}
        found = []
        for prerequisite in paper.prerequisites:
            item = missing.get(prerequisite.concept)
            disposition = "study_step" if prerequisite.concept in steps else "covered_by_paper" if item is not None and item.satisfied else "not_planned"
            found.append({"concept": prerequisite.concept, "evidence_strength": prerequisite.evidence_strength, "disposition": disposition, "reason": getattr(item, "reason", "")})
        return found

    @staticmethod
    def _structure(equation, glossary) -> dict:
        """The equation's sides, relation, operators, readable rendering and used symbols with the paper's own meanings (backend/parsing/equation_structure.py), with its page and section as the evidence for them."""
        from backend.parsing import equation_structure

        annotated = equation_structure.annotate(equation, glossary)
        return {"lhs": annotated.lhs, "relation": annotated.relation, "rhs": annotated.rhs, "rendered": annotated.rendered, "operators": annotated.operators, "symbols": annotated.symbols, "quality": annotated.quality, "quality_notes": annotated.quality_notes,
                "evidence": {"page_number": getattr(equation, "page_number", None), "section": equation.section, "tag": getattr(equation, "tag", "")}}

    @staticmethod
    def _workload_steps(paper: Paper) -> list:
        """[{concept, hours}] of every step the learner has to work through: the plan's own steps, then the paper's mathematics steps (as the calendar schedules them)."""
        return [{"concept": step.concept, "hours": step.estimated_hours} for step in paper.learning_plan] + [{"concept": step["concept"], "hours": step["estimated_hours"]} for step in math_plan.paper_steps(paper)]

    @staticmethod
    def _math_subtopics(paper: Paper) -> list:
        """The specific mathematical skills the paper's equations need, each with the equations that need it (see backend/parsing/math_subtopics.py)."""
        from backend.parsing.math_subtopics import analyse

        return analyse(paper.equations)

    @staticmethod
    def _equations(paper: Paper) -> list:
        """Each extracted equation with the detected concepts its section discusses, so a reader knows which
        concepts to be comfortable with before the mathematics. The link is the equation itself plus the 300
        characters of its section that lead up to it (the extractor only knows the equation's line and section)."""

        sections = {section.title: section.content.lower() for section in paper.sections}

        def context(equation) -> str:
            content = sections.get(equation.section, "")
            expression = equation.expression.lower()
            at = content.find(expression)
            if at < 0 and (getattr(equation, "anchor", None) or ""):  # an equation rebuilt from the layout: its first piece is where the section's text has it
                def plain(text):  # the layout has the real minus sign where the text layer has a hyphen
                    return " ".join(text.lower().replace("\u2212", "-").split())

                content, expression = plain(content), plain(equation.anchor)
                at = content.find(expression)
                if at < 0:
                    expression = expression[:12]
                    at = content.find(expression)
            return expression if at < 0 else content[max(0, at - 300):at + len(expression)]

        terms = {
            concept.name: (concept.name.lower(), *(alias.lower() for alias in registry_aliases(concept.name)))
            for concept in paper.concepts
        }

        from backend.parsing import equation_links

        links = equation_links.link(paper)
        paper.symbol_glossary = equation_links.glossary(links)

        def concepts_of(equation):
            found = [name for name, names in terms.items() if any(re.search(rf"\b{re.escape(term)}s?\b", context(equation)) for term in names)]
            linked = links.get(equation.equation_id, {})
            for item in [*linked.get("references", []), linked.get("introduction") or {}]:  # the paper's own sentences about the equation name its concepts too
                found += [name for name in item.get("concepts", []) if name not in found]
            return found

        return [
            {
                "id": equation.equation_id,
                "expression": equation.expression,
                "section": equation.section,
                "page_number": getattr(equation, "page_number", None),
                "tag": getattr(equation, "tag", ""),
                "concepts": concepts_of(equation),
                "references": links.get(equation.equation_id, {}).get("references", []),
                "introduction": links.get(equation.equation_id, {}).get("introduction"),
                "symbols": links.get(equation.equation_id, {}).get("symbols", []),
                "structure": LearningReportGenerator._structure(equation, paper.symbol_glossary),
            }
            for equation in paper.equations
        ]

    def generate(
        self,
        paper: Paper,
    ) -> dict:

        study_order = {step.concept: step.order for step in paper.learning_plan}  # resources follow the plan

        # Prerequisites are listed most-needed first (the study plan keeps its own pedagogical order: foundations before what builds on them).
        from backend.prerequisites.prerequisite_detector import rank_prerequisites

        not_analysed = self._not_analysed(paper)
        ranked = rank_prerequisites(paper.prerequisites)
        position = {prerequisite.concept: index for index, prerequisite in enumerate(ranked)}
        importance = {prerequisite.concept: prerequisite.importance for prerequisite in ranked}
        strength = {prerequisite.concept: prerequisite.evidence_strength for prerequisite in ranked}
        reasons = {prerequisite.concept: prerequisite.strength_reasons for prerequisite in ranked}

        report = {

            "paper": {

                "title": paper.metadata.title,

                "author": paper.metadata.author,

                "pages": paper.metadata.page_count,
            },

            "statistics": {

                "sections": len(paper.sections),

                "paragraphs": len(paper.paragraphs),

                "equations": len(paper.equations),

                "figures": len(paper.figures),

                "tables": len(paper.tables),
                "tables_with_rows": sum(1 for table in paper.tables if getattr(table, "detected", True)),

                "references": len(paper.references),

                "algorithms": len(paper.algorithms),

                "concepts": len(paper.concepts),
            },

            "concepts": [

                concept.name

                for concept in paper.concepts
            ],

            "concepts_without_prerequisite_rules": list(paper.concepts_without_rules),  # their prerequisites are unknown, not absent

            "equations": self._equations(paper),
            "symbol_glossary": getattr(paper, "symbol_glossary", []),
            "concept_relationships": [{"source": e.source.replace("concept:", "", 1), "target": e.target.replace("concept:", "", 1), "relationship": e.relationship, "evidence": e.evidence}
                                      for e in getattr(getattr(paper, "knowledge_graph", None), "edges", []) if getattr(e, "evidence", None)],

            "math_subtopics": self._math_subtopics(paper),
            "math_plan": math_plan.build(self._math_subtopics(paper)),  # the same skills as study steps with hours and diagnostics (backend/math_plan.py)
            "custom_prerequisite_proposals": self._custom_prerequisite_proposals(paper),
            "candidate_concepts": (candidates := self._candidates(paper)),
            "candidate_prerequisite_proposals": self._candidate_proposals(paper, candidates),
            "extraction_confidence": self._confidence(paper),

            "concept_evidence": self._concept_evidence(paper),

            "not_analysed_terms": not_analysed[:self.NOT_ANALYSED_LIMIT],
            "not_analysed_total": len(not_analysed),
            "not_analysed_note": self.NOT_ANALYSED_NOTE if not_analysed else "",

            "prerequisite_tree": _prerequisite_tree(paper),

            "study_paths": build_paths(paper),

            "learning_paths": {

                explanation.concept: (
                    self.learning_path_generator.generate(
                        paper.knowledge_graph,
                        explanation.concept,
                    )
                )

                for explanation in paper.concept_explanations
            },

            "difficulty": {

                explanation.concept:

                explanation.difficulty

                for explanation in paper.concept_explanations
            },

            "stated_prerequisites": getattr(paper, "stated_prerequisites", []),
            "concept_roles": getattr(paper, "concept_roles", {}),
            "weak_prerequisites": getattr(paper, "weak_prerequisites", []),
            "gated_prerequisites": getattr(paper, "gated_prerequisites", []),
            "unmatched_prerequisite_cues": getattr(paper, "unmatched_prerequisite_cues", []),
            "prerequisites": [

                {
                    "concept": prerequisite.concept,
                    "optional_remaining":
                        getattr(paper.readiness, "optional_remaining", 0),

                    "reason": prerequisite.reason,
                    "confidence": prerequisite.confidence,
                    "importance": prerequisite.importance,
                    "importance_reason": prerequisite.importance_reason,
                    "evidence": prerequisite.evidence,
                    "evidence_note": prerequisite.evidence_note,
                    "evidence_strength": prerequisite.evidence_strength,
                    "strength_reasons": prerequisite.strength_reasons,
                    "provenance": getattr(prerequisite, "provenance", "inferred"),
                    "stated_by_paper": getattr(prerequisite, "stated_by_paper", []),
                    "rule_provenance": prerequisite_graph.edges_into([c.name for c in paper.concepts], prerequisite.concept),  # where each rule edge comes from (kind, source, rationale)
                }

                for prerequisite in ranked
            ],

            "missing_prerequisites": [

                {
                    "concept": prerequisite.concept,
                    "satisfied": prerequisite.satisfied,
                    "reason": prerequisite.reason,
                    "status": "known" if prerequisite.reason == KNOWN_REASON else prerequisite.status,
                    "mentions": prerequisite.mentions,
                    "sections": getattr(prerequisite, "sections", []),
                    "importance": importance.get(prerequisite.concept, ""),
                    "evidence_strength": strength.get(prerequisite.concept, ""),
                    "strength_reasons": reasons.get(prerequisite.concept, []),
                }

                for prerequisite in sorted(paper.missing_prerequisites, key=lambda item: position.get(item.concept, len(position)))
            ],

            "learning_plan": [

                {
                    "step": step.order,
                    "concept": step.concept,
                    "estimated_hours": step.estimated_hours,
                    "hours_source": getattr(step, "hours_source", "curated"),
                    "after": list(getattr(step, "after", [])),
                }

                for step in paper.learning_plan
            ],

            "plan_coverage": self._plan_coverage(paper),

            "paper_difficulty": (

                {
                    "level": paper.difficulty.level,
                    "score": paper.difficulty.score,
                    "explanation": paper.difficulty.explanation,
                }

                if paper.difficulty is not None
                else None
            ),

            "study_time": (

                {
                    "total_hours":
                        paper.study_time.total_hours,

                    "recommended_days":
                        paper.study_time.recommended_days,

                    "hours_per_day":
                        paper.study_time.average_hours_per_day,

                    "daily_hours": getattr(paper.study_time, "daily_hours", 3.0),

                    "schedule": getattr(paper.study_time, "schedule", []),

                    "step_hours": self._workload_steps(paper),  # its mathematics steps too

                    # the plan's own steps and its mathematics steps (the calendar's step list), studied ones counted as done
                    "completed_hours": round(paper.study_time.total_hours - (left := sum(step["hours"] for step in self._workload_steps(paper) if step["concept"] not in {
                        item.concept for item in paper.study_progress if item.completed})), 2),

                    "remaining_hours": round(left, 2),
                }

                if paper.study_time is not None
                else None
            ),

            "difficulty_explanations": [

                {
                    "title": explanation.title,
                    "description": explanation.description,
                }

                for explanation
                in paper.difficulty_explanations
            ],

            "study_actions": [

                {
                    "priority": action.priority,
                    "title": action.title,
                    "description": action.description,
                }

                for action in paper.study_actions
                # a concept the learner has finished is no longer something to study
                if action.title not in {
                    f"Study {item.concept}" for item in paper.study_progress if item.completed
                }
            ],

            "learning_resources": [

                {
                    "concept": resource.concept,
                    "title": resource.title,
                    "provider": resource.provider,
                    "url": resource.url,
                    "estimated_hours": resource.estimated_hours,
                }

                for resource
                in sorted(
                    paper.learning_resources,
                    key=lambda item: study_order.get(item.concept, len(study_order)),
                )
            ],

            "study_roadmap": [

                {
                    "step": roadmap.step,
                    "concept": roadmap.concept,
                    "resource": roadmap.resource_title,
                    "provider": roadmap.provider,
                    "estimated_hours": roadmap.estimated_hours,
                }

                for roadmap
                in paper.study_roadmap
            ],

            "study_progress": [

                {
                    "concept": progress.concept,
                    "completed": progress.completed,
                    "progress_percent": progress.progress_percent,
                }

                for progress
                in paper.study_progress
            ],

            "readiness": (

                {
                    "progress_percent":
                        paper.readiness.progress_percent,

                    "ready_to_read":
                        paper.readiness.ready_to_read,

                    "completed_concepts":
                        paper.readiness.completed_concepts,

                    "total_concepts":
                        paper.readiness.total_concepts,

                    "status":
                        paper.readiness.status,

                    "reason":
                        getattr(paper.readiness, "reason", ""),
                }

                if paper.readiness is not None
                else None
            ),

            "prerequisite_justifications": [

                {
                    "concept": item.concept,
                    "justification": item.justification,
                    "basis": getattr(item, "basis", "registry_rule"),
                    "evidence": list(getattr(item, "evidence", [])),
                    "generic_explanation": getattr(item, "generic_explanation", ""),
                    "evidence_grade": getattr(item, "evidence_grade", "none"),
                }

                for item
                in paper.prerequisite_justifications
            ],
        }

        from backend.extraction_confidence import propagate

        return propagate(report)  # flags what rests on an unreliable extraction (see backend/extraction_confidence.py)
