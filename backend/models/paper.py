from dataclasses import dataclass, field

from backend.ingestion import (
    DocumentMetadata,
    RawPage,
)
from backend.interaction import ResearchObject
from .concept import DetectedConcept
from .knowledge_graph import KnowledgeGraph


@dataclass
class PaperSection:
    title: str
    content: str
    page_number: int | None = None  # the page the heading is on (None for a legacy session or when it cannot be located)
    heading_source: str = "text"  # "text": recognised from its wording or numbering; "layout": from its typography (size or bold)


@dataclass
class Equation:
    equation_id: int
    expression: str
    section: str
    page_number: int | None = None  # the page the equation is on (None when it was found in text without layout)
    tag: str = ""  # the equation number printed beside it ("7" for "(7)"), "" when it has none
    anchor: str = ""  # its first piece as the text layer reads it: where to find the equation in its section's text
    # Its structure (backend/parsing/equation_structure.py); empty on a session saved before it existed.
    lhs: str = ""  # the text before the first relation outside brackets, "" when the equation has no relation
    rhs: str = ""  # the text after it (the whole rendered expression when there is no relation)
    relation: str = ""  # =, ≈, ∝, ≡, :=, ←, ≤ or ≥
    rendered: str = ""  # the expression with fraction bars, stray full stops and spacing repaired
    operators: list = field(default_factory=list)  # ["sum", "logarithm", ...]
    symbols: list = field(default_factory=list)  # [{symbol, meaning?, sentence?, page_number?}]: the symbols it uses, with the paper's own words for them where it gives some
    quality: str = ""  # "ok" or "garbled" (a reading the text layer made unreliable); "" on a session saved before the check existed
    quality_notes: list = field(default_factory=list)  # why it is garbled: ["doubled glyphs", ...]


@dataclass
class PaperFigure:
    figure_id: int
    page_number: int
    image_index: int
    width: int
    height: int
    label: str = ""  # the caption's own number ("3" for "Figure 3"); empty for a picture no caption names
    caption: str = ""
    detected_by: str = "image"  # "image": an embedded picture; "drawing": vector graphics near the caption; "caption_only": the caption exists, no picture or drawing was found


@dataclass
class PaperTable:
    table_id: int
    page_number: int
    rows: list[list[str]]
    label: str = ""  # the caption's own number ("3" for "Table 3"); empty when the paper has no table captions
    caption: str = ""
    detected: bool = True  # False: the caption exists but no ruled grid was found for it, so `rows` is empty (nothing is invented)
    source: str = "ruled"  # "ruled" (drawn grid lines) or "geometry" (word positions of a table drawn without rules); "" when nothing was found
    row_provenance: list = field(default_factory=list)  # [{page, bbox}] per row of a geometry table: where on the page the row was read


@dataclass
class PaperReference:
    reference_number: int
    raw_text: str
    label: str = ""  # the bracketed author-year label an entry carries in some bibliographies ("Askell et al., 2021"), exactly as printed; "" for numbered entries


@dataclass
class Citation:
    citation_id: int
    reference_number: int
    context: str
    section: str


@dataclass
class Experiment:
    experiment_id: int
    title: str
    description: str
    section: str


@dataclass
class RelatedPaper:
    reference_number: int
    title: str
    authors: list[str]
    year: int | None
    relationship: str
    similarity_score: float | None
    venue: str = ""  # what the reference lists after the title (a conference, a journal, "arXiv preprint ..."); empty when it could not be told apart
    arxiv_id: str | None = None  # an identifier is recorded only when the reference text itself contains one
    doi: str | None = None


@dataclass
class Paragraph:
    paragraph_id: int
    section_title: str
    content: str
    page_number: int | None = None  # the page the paragraph starts on (None for a legacy session or when it cannot be located)


@dataclass
class PaperAlgorithm:
    algorithm_id: int
    title: str
    content: str
    section: str


@dataclass
class ConceptExplanation:
    concept: str
    definition: str
    difficulty: str


@dataclass
class Prerequisite:
    concept: str
    reason: str
    confidence: float  # the share of the paper's rule-bearing concepts that need this prerequisite (see PrerequisiteDetector)
    importance: str = ""  # "essential" or "supporting"
    importance_reason: str = ""
    dependent_mentions: int = 0  # mentions in the paper of the concepts that need it (concepts without a count add nothing)
    evidence: list = field(default_factory=list)  # [{concept, relation: direct|indirect, occurrences: int|None}] per dependent concept
    evidence_note: str = ""  # what the evidence does and does not show
    # How well the paper itself supports this recommendation: "strong", "moderate" or "weak" ("" in sessions saved before it existed). It is a
    # rule-based grading of the dependent concepts' mentions and sections (see PrerequisiteDetector.grade), not a probability.
    evidence_strength: str = ""
    strength_reasons: list = field(default_factory=list)  # concise reasons for the grade, one per dependent concept
    provenance: str = "inferred"  # "inferred" (PreReqAI's table), "inferred+stated" (the table, and the paper says it is needed) or "stated" (only the paper says so)
    stated_by_paper: list = field(default_factory=list)  # [{passage_id, sentence, page_number, section, cue}]: the paper's own sentences


@dataclass
class MissingPrerequisite:
    concept: str
    satisfied: bool
    reason: str
    status: str = ""  # covered | mentioned_only | not_mentioned | unknown (no mention count available)
    mentions: "int | None" = None  # the paper's mentions of this concept; None when no count is available
    sections: list = field(default_factory=list)  # [{section, mentions, role}]: where the mentions are; role: instructional | related | other


@dataclass
class LearningStep:
    order: int
    concept: str
    estimated_hours: int
    hours_source: str = "curated"  # "curated" (the planner's table), "resource" (the hours of the concept's curated study link) or "estimated" (from the concept's depth in the prerequisite graph: a stated estimate, not a curated fact)
    after: list = field(default_factory=list)  # the concepts of this plan that this step builds on, all of which come earlier


@dataclass
class PaperDifficulty:
    level: str
    score: float
    explanation: str


@dataclass
class StudyTimeEstimate:
    total_hours: int
    recommended_days: int
    average_hours_per_day: float
    daily_hours: float = 3.0  # the learner's available hours per day the schedule was built for
    schedule: list = field(default_factory=list)  # [{day, hours, items: [{concept, hours}]}]; sessions saved earlier lack it


@dataclass
class DifficultyExplanation:
    title: str
    description: str


@dataclass
class StudyAction:
    priority: int
    title: str
    description: str


@dataclass
class LearningResource:
    concept: str
    title: str
    provider: str
    url: str
    estimated_hours: int


@dataclass
class RoadmapStep:
    step: int
    concept: str
    resource_title: str
    provider: str
    estimated_hours: int


@dataclass
class StudyProgress:
    concept: str
    completed: bool
    progress_percent: int


@dataclass
class PaperReadiness:
    progress_percent: int | None  # None: not assessed (the paper has no concept to study)
    ready_to_read: bool | None
    completed_concepts: int
    total_concepts: int
    status: str
    reason: str = ""  # why it was not assessed ("no_concepts_detected"), else empty
    optional_remaining: int = 0  # supporting steps not yet studied: recommended, but they do not block readiness


@dataclass
class PrerequisiteJustification:
    concept: str
    justification: str
    basis: str = "registry_rule"  # "paper_evidence": the justification quotes a sentence that states or shows the dependency; "paper_mention": the paper only mentions it; "registry_rule": it says the prerequisite is implied by a rule and not discussed in this paper
    evidence: list = field(default_factory=list)  # [{passage_id, sentence, page_number, section, about, relation}] exact quotations, at most two
    generic_explanation: str = ""  # background knowledge about the prerequisite, NOT evidence from this paper
    evidence_grade: str = "none"  # "relation": a quoted sentence ties the prerequisite to a concept that needs it or states a dependency; "mention": the paper only mentions it; "none": it does not discuss it


@dataclass
class Paper:
    source_path: str

    metadata: DocumentMetadata

    pages: list[RawPage] = field(default_factory=list)

    sections: list[PaperSection] = field(default_factory=list)

    equations: list[Equation] = field(default_factory=list)

    figures: list[PaperFigure] = field(default_factory=list)

    tables: list[PaperTable] = field(default_factory=list)

    references: list[PaperReference] = field(default_factory=list)

    citations: list[Citation] = field(default_factory=list)

    experiments: list[Experiment] = field(default_factory=list)

    related_papers: list[RelatedPaper] = field(default_factory=list)
    domain_abstained = False  # set by the concept detector for a document it judges not to be machine learning (a plain attribute, not a dataclass field: it is not saved)

    paragraphs: list[Paragraph] = field(default_factory=list)

    algorithms: list[PaperAlgorithm] = field(default_factory=list)

    concepts: list[DetectedConcept] = field(default_factory=list)

    # Diagnostic only: acronym-defined terms the concept registry does not know (never treated as detected concepts).
    unrecognised_terms: list[str] = field(default_factory=list)

    # Diagnostic only: registered vs detected concept counts for this document (see concept_detection_coverage).
    concept_coverage: dict = field(default_factory=dict)

    knowledge_graph: KnowledgeGraph = field(
        default_factory=KnowledgeGraph
    )

    concept_explanations: list[
        ConceptExplanation
    ] = field(default_factory=list)

    prerequisites: list[
        Prerequisite
    ] = field(default_factory=list)

    stated_prerequisites: list = field(default_factory=list)  # [{subject, kind, cue, sentence, page_number, section, passage_id}] the paper states itself (backend/parsing/stated_prerequisites.py)
    unmatched_prerequisite_cues: list = field(default_factory=list)  # prerequisite-cue sentences naming nothing PreReqAI knows: shown, never turned into prerequisites

    # Diagnostic only: detected concepts with no entry at all in the prerequisite rules. That means "unsupported", not
    # "needs nothing" (a rule with an empty list is the explicit way to say the latter).
    concepts_without_rules: list[str] = field(default_factory=list)
    gated_prerequisites: list = field(default_factory=list)  # [{concept, reason}]: mathematical subjects the rules implied but the paper shows no use of (backend/prerequisites/math_gating.py)
    weak_prerequisites: list = field(default_factory=list)  # [{concept, reason}]: prerequisites only a weakly supported concept (one mention) would imply; not recommended
    symbol_glossary: list = field(default_factory=list)  # [{symbol, meaning, sentence, page_number, section, equations}] from 'where X denotes ...' sentences (see parsing/equation_links.py)
    concept_roles: dict = field(default_factory=dict)  # {concept: {role: contribution|background|incidental, mentions, sections, evidence}} (see prerequisites/concept_roles.py)

    missing_prerequisites: list[
        MissingPrerequisite
    ] = field(default_factory=list)

    learning_plan: list[
        LearningStep
    ] = field(default_factory=list)

    difficulty: PaperDifficulty | None = None

    study_time: StudyTimeEstimate | None = None

    hours_per_day: float = 3.0  # the learner's daily study time; sessions saved before it existed read the class default

    difficulty_explanations: list[
        DifficultyExplanation
    ] = field(default_factory=list)

    study_actions: list[
        StudyAction
    ] = field(default_factory=list)

    learning_resources: list[
        LearningResource
    ] = field(default_factory=list)

    study_roadmap: list[
        RoadmapStep
    ] = field(default_factory=list)

    study_progress: list[
        StudyProgress
    ] = field(default_factory=list)

    # Concepts studied before being marked known: dropped from the plan, restored if the learner un-marks known.
    studied_while_known: list[str] = field(default_factory=list)

    readiness: PaperReadiness | None = None

    prerequisite_justifications: list[
        PrerequisiteJustification
    ] = field(default_factory=list)

    interactive_objects: list[
        ResearchObject
    ] = field(default_factory=list)
