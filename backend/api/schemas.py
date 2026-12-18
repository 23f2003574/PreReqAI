"""Typed success bodies for the learner endpoints, documented in /openapi.json (the committed snapshot is backend/openapi_snapshot.json).

Every success body is the shared envelope `SuccessEnvelope` (status, feature, stage, warnings) plus the keys of its endpoint. The models are documentation and contract: they are attached to the OpenAPI document and
checked against real responses by the contract tests and, in the test suite and the CI server jobs, by runtime validation (PREREQAI_VALIDATE_RESPONSES=1, off by default for users: a body is never reshaped or filtered), and every model allows extra keys, so adding a key to a response is
compatible. Failures share `FailureEnvelope` (backend/api/workflow_result.py).
Regenerate the snapshot after an intended API change with: python -m backend.openapi_contract"""
from typing import Annotated, Any, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, model_validator


class SuccessEnvelope(BaseModel):
    """The shared body of a successful request: the endpoint's own keys follow these."""

    model_config = ConfigDict(extra="allow")
    status: Literal["success"] = "success"
    feature: Optional[str] = Field(default=None, description="The feature that answered, e.g. Spaced Review")
    stage: Optional[str] = None
    warnings: list[str] = Field(default_factory=list)


class _Plain(BaseModel):
    model_config = ConfigDict(extra="allow")


class _Open(BaseModel):
    """A nested record: the keys named here are checked, any other key is allowed so a response can grow."""

    model_config = ConfigDict(extra="allow")


class SessionSummary(_Open):
    session_id: str
    paper_title: Optional[str] = None
    created_at: Optional[float] = None
    readiness: Optional[str] = None
    progress: Optional[dict[str, Any]] = None
    quiz_attempts: int = 0


class StudyProgressItem(_Open):
    concept: str
    completed: bool
    progress_percent: float


class Readiness(_Open):
    progress_percent: Optional[float] = None  # None: not assessed (the paper has no concept to study)
    ready_to_read: Optional[bool] = None
    completed_concepts: int
    total_concepts: int
    status: str
    reason: str = ""


class Resource(_Open):
    concept: str
    title: str
    provider: Optional[str] = None
    url: Optional[str] = None
    estimated_hours: Optional[float] = None


class ProfileRow(_Open):
    name: str
    readable: bool
    known: int = 0
    studied: int = 0
    questions: int = 0
    due: int = 0


class ReviewItem(_Open):
    concept: Optional[str] = None  # None for a fill-in-the-blank paper question: its concept is its answer, so it is not listed before it is answered
    question_id: Optional[str] = None
    kind: Optional[str] = None  # "cloze" when the concept is withheld


class QuizProgress(_Open):
    attempts: int
    concepts: list[Any] = Field(default_factory=list)


class PassageRef(_Open):
    sentence: Optional[str] = None
    passage_id: Optional[str] = None
    page_number: Optional[int] = None


class ConceptEvidence(_Open):
    concept: str
    occurrences: int = 0
    passages: list[PassageRef] = Field(default_factory=list)


class ReadingItem(_Open):
    concept: Optional[str] = None


class PlanStep(_Open):
    concept: str
    hours: Optional[float] = None
    adapted: Optional[bool] = None


class Provenance(_Open):
    source: str
    human_reviewed: bool
    note: str = ""


class Verdict(_Open):
    correct: Optional[bool] = None
    explanation: Optional[str] = None


class Topic(_Open):
    concept: str
    kind: Optional[str] = None
    questions: Optional[int] = None


class PaperQuestion(_Open):
    question_id: str
    concept: Optional[str] = None  # never served before the answer: a cloze item's concept is its answer (the verdict names it)
    prompt: str
    number: int
    of: int
    page_number: Optional[int] = None
    section: Optional[str] = None
    kind: Optional[str] = None
    provenance: Optional[Provenance] = None


class PaperInfo(_Open):
    title: Optional[str] = None
    author: Optional[str] = None
    pages: Optional[int] = None


class Statistics(_Open):
    sections: int = 0
    paragraphs: int = 0
    equations: int = 0
    figures: int = 0
    tables: int = 0
    references: int = 0
    concepts: int = 0


class Relationship(_Open):
    source: str
    target: str
    relationship: Optional[str] = None


class ExtractionWarning(_Open):
    signal: str
    severity: str
    message: str
    action: Optional[str] = None


class ExtractionConfidence(_Open):
    level: str
    warnings: list[ExtractionWarning] = Field(default_factory=list)


class TreeNode(_Open):
    concept: str
    satisfied: Optional[bool] = None
    studied: Optional[bool] = None


class AnalysisReport(_Open):
    """The sections of a finished analysis that a learner reads; further keys are allowed so the report can grow."""

    paper: PaperInfo
    statistics: Statistics
    concepts: list[str] = Field(default_factory=list)
    concept_relationships: list[Relationship] = Field(default_factory=list)
    concept_evidence: list[ConceptEvidence] = Field(default_factory=list)
    extraction_confidence: Optional[ExtractionConfidence] = None
    prerequisite_tree: list[TreeNode] = Field(default_factory=list)
    study_progress: list[StudyProgressItem] = Field(default_factory=list)
    readiness: Optional[Readiness | str] = None  # a string in reports of workflow-only outputs


class TutorQuestion(_Open):
    question_id: str
    question: str
    answered: Optional[bool] = None


class TutorResponse(_Open):
    answer: str
    confidence: Optional[Any] = None
    citations: list[Any] = Field(default_factory=list)


class CurriculumPaper(_Open):
    title: Optional[str] = None
    reason: Optional[str] = None


class CustomConcept(_Open):
    name: Optional[str] = None
    concept: Optional[str] = None


class ExportedSession(_Open):
    session_id: str
    paper_title: Optional[str] = None


class ExportedProfile(_Open):
    name: str


class RemediationQuestion(_Open):
    """A missed question to review, with its correct answer."""

    kind: Literal["question"] = "question"
    question_id: str
    question: str
    answer: str
    explanation: str = ""


class RemediationCorrection(_Open):
    """The correction of a wrong belief the learner chose repeatedly (a hypothesis written by an AI assistant, see `reviewed`); it has no question or answer of its own."""

    kind: Literal["correction"] = "correction"
    misconception_id: str
    misconception: str
    correction: str
    times_chosen: int = 0
    provenance: Optional[str] = None
    reviewed: bool = False


RemediationItem = Annotated[Union[RemediationQuestion, RemediationCorrection], Field(discriminator="kind")]


def _model(model_name, doc, /, **fields):
    """A SuccessEnvelope subclass `name` with the typed `fields` ({key: (type, default)})."""
    annotations = {key: spec[0] for key, spec in fields.items()}
    namespace = {"__doc__": doc, "__annotations__": annotations, **{key: spec[1] for key, spec in fields.items()}}
    return type(model_name, (SuccessEnvelope,), namespace)


SessionList = _model("SessionListResponse", "The analyses this server holds.", sessions=(list[SessionSummary], ...), unreadable=(list[str], Field(default_factory=list)))
SessionDeleted = _model("SessionDeletedResponse", "An analysis was deleted.", session_id=(str, ...), deleted=(bool, True))
SessionView = _model("SessionViewResponse", "One saved analysis with its plan, progress and readiness. `status` is the saved session's own state, not the envelope's success marker.", status=(str, ...), session_id=(str, ...), paper_title=(Optional[str], None), plan_start=(Optional[str], None),
                     study_progress=(list[StudyProgressItem], Field(default_factory=list)), readiness=(Optional[Readiness], None), next_resources=(Optional[list[Resource]], None))
Progress = _model("StudyProgressResponse", "The study progress of one analysis after a change.", session_id=(str, ...), study_progress=(list[StudyProgressItem], Field(default_factory=list)))
Job = _model("JobResponse", "An analysis job's state (`status` is the job's own state: running, succeeded, failed...); the finished report is under `result`.", status=(str, ...), feature=(Optional[str], "analysis"), job_id=(Optional[str], None), state=(Optional[str], None))
Analysis = _model("AnalysisResponse", "A finished analysis: the report and the session that holds it.", session_id=(Optional[str], None), report=(Optional[AnalysisReport], None))
ReadingList = _model("ReadingListResponse", "Prerequisite readings for an analysis.", session_id=(str, ...), reading_list=(list[ReadingItem], ...))
Evidence = _model("EvidenceResponse", "Where the paper supports each concept.", session_id=(str, ...), evidence=(list[ConceptEvidence], ...))
Calendar = _model("CalendarResponse", "The study calendar of an analysis.", session_id=(str, ...), plan_start=(Optional[str], None))
Quiz = _model("QuizResponse", "A quiz question, its verdict or the learner's progress.", session_id=(Optional[str], None), progress=(Optional[QuizProgress], None), question_id=(Optional[str], None), concept=(Optional[str], None),
              difficulty=(Optional[str], None), question=(Optional[str], None), number=(Optional[int], None), of=(Optional[int], None), provenance=(Optional[Provenance], None), options=(Optional[list[str]], None),
              weak_distractors=(Optional[bool], None), confidence_levels=(Optional[list[str]], None), graded=(Optional[bool], None), verdict=(Optional[Verdict], None), assessed=(Optional[dict[str, Any]], None),
              questions=(Optional[list[PaperQuestion]], None), note=(Optional[str], None), answer=(Optional[str], None), explanation=(Optional[str], None), quotation=(Optional[str], None), page_number=(Optional[int], None),
              section=(Optional[str], None), suggest_known=(Optional[list[dict[str, Any]]], None), topics=(Optional[list[Topic]], None))
Adaptive = _model("AdaptivePlanResponse", "The adaptive study plan and what it is based on.", session_id=(Optional[str], None), adaptation_confirmed=(Optional[bool], None), overrides=(Optional[dict[str, Any]], None), plan=(Optional[list[PlanStep]], None), remediation=(Optional[dict[str, list[RemediationItem]]], None))
Suggestions = _model("SuggestionsResponse", "Concepts the learner may already know.", session_id=(str, ...), concept=(str, ...), dismissed=(bool, ...), suggest_known=(list[dict[str, Any]], Field(default_factory=list)))
Answer = _model("TutorAnswerResponse", "An answer to a learner's question about the paper.", question=(Optional[TutorQuestion], None), workflow_plan=(list[str], Field(default_factory=list)), responses=(list[TutorResponse], Field(default_factory=list)))
Profiles = _model("ProfilesResponse", "The learner profiles this server keeps.", profiles=(list[ProfileRow], ...))
Profile = _model("ProfileResponse", "One learner profile: what the learner knows, has studied and answered.", name=(str, ...), known=(Optional[list[str]], None), studied=(Optional[list[str]], None), schema_version=(Optional[int], None))
ProfileExport = _model("ProfileExportResponse", "A learner profile as an importable document (it carries no profile name: the importer chooses one).", format=(Optional[str], None), schema_version=(Optional[int], None),
                      known=(Optional[list[str]], None), studied=(Optional[list[str]], None))
class AttemptLogEvent(_Open):
    """One graded answer of an attempt log, as backend/prereqai_eval/predictive.py reads it."""

    learner: str = Field(description="a keyed pseudonym, not the profile name")
    concept: str
    question_id: str
    time: Optional[str] = Field(default=None, description="ISO 8601; null when the answer was saved without a time")
    correct: bool
    confidence: Optional[Literal["low", "medium", "high"]] = None
    answer_format: Literal["choice", "text", "self_graded", "mixed", "unknown"] = "choice"


Probability = Annotated[float, Field(ge=0.0, le=1.0)]


class TrajectoryPoint(_Open):
    """The estimate after one dated assessed answer: observed (`correct`) and estimated (`p` with its 90% interval) kept apart."""

    time: str = Field(description="when the answer was given, ISO 8601 UTC")
    answers: int = Field(ge=1, description="assessed answers up to and including this one")
    correct: bool
    p: Probability
    low: Probability
    high: Probability
    mastered: bool


class TrajectoryConcept(_Open):
    """One concept's progression; `history` is none (no assessed answer), sparse (fewer than 3 dated answers: no trend) or ok."""

    concept: str
    quantity: Literal["ability"] = "ability"
    interval: float = 0.9
    answers: int = Field(ge=0)
    undated_answers: int = Field(default=0, ge=0)
    history: Literal["none", "sparse", "ok"]
    points: list[TrajectoryPoint] = Field(default_factory=list)


AttemptLogExport = _model("AttemptLogExportResponse", "A learner's graded answers as a pseudonymised prereqai-attempt-log (version 1): pseudonymised, not anonymous.", format=(Literal["prereqai-attempt-log"], ...), version=(Literal[1], ...),
                         provenance=(Literal["real", "synthetic", "unknown"], ...), provenance_evidence=(Optional[str], None), events=(list[AttemptLogEvent], ...), export=(Optional[dict], None))
Trajectory = _model("MasteryTrajectoryResponse", "A learner's mastery progression per concept: the estimate (ability, with its 90% interval) after each dated assessed answer; sparse or undated histories are said so.", profile=(str, ...), concepts=(list[TrajectoryConcept], Field(default_factory=list)))


class LearnerConsentResponse(SuccessEnvelope):
    """A learner's recorded consent to research export of their attempts (state none, granted, revoked, expired or invalid; valid only when granted)."""

    state: Literal["none", "granted", "revoked", "expired", "invalid"]
    valid: bool = False
    learner: Optional[str] = None
    purpose: Optional[Literal["attempt-log-export"]] = None
    statement: Optional[str] = None
    granted_at: Optional[str] = Field(default=None, description="ISO 8601")
    expires_at: Optional[str] = Field(default=None, description="ISO 8601; null for no end date")
    revoked_at: Optional[str] = Field(default=None, description="ISO 8601; set once consent is withdrawn")
    reason: Optional[str] = Field(default=None, description="why an invalid record is not valid")

    @model_validator(mode="after")
    def _valid_only_when_granted(self):
        if self.valid != (self.state == "granted"):
            raise ValueError("valid must be true exactly when the state is granted")
        return self


LearnerConsent = LearnerConsentResponse
ProfileDeleted = _model("ProfileDeletedResponse", "A learner profile was deleted.", name=(str, ...), deleted=(bool, True))
Review = _model("ReviewResponse", "Spaced review: the due queue, a question, a graded answer or the schedule.", profile=(str, ...), question_id=(Optional[str], None), due=(Optional[list[ReviewItem]], None), upcoming=(Optional[list[ReviewItem]], None), next_review=(Optional[str], None))
Curriculum = _model("CurriculumResponse", "A combined plan for several analyses.", papers=(list[CurriculumPaper], Field(default_factory=list)), citations=(Optional[dict[str, list[Any]]], None))
CustomConcepts = _model("CustomConceptsResponse", "The learner's confirmed custom concepts and prerequisites.", concepts=(Optional[list[CustomConcept]], None), store=(Optional[str], None))
MyExport = _model("MyDataExportResponse", "Everything the API can read for the authenticated learner.", format=(Optional[str], None), schema_version=(Optional[int], None), profiles=(list[ExportedProfile], Field(default_factory=list)),
                  sessions=(list[ExportedSession], Field(default_factory=list)), session_records=(list[ExportedSession], Field(default_factory=list)), custom_concepts=(Optional[list[CustomConcept]], None), question_flags=(list[Any], Field(default_factory=list)), truncated=(list[str], Field(default_factory=list)))
MyErased = _model("MyDataErasedResponse", "What an erase removed, by kind.", removed=(dict[str, int], ...))


class Health(BaseModel):
    """The liveness body: the service is up (more detail only for a caller who may see the configuration)."""

    model_config = ConfigDict(extra="allow")
    status: str
    service: Optional[str] = None
    version: Optional[str] = None
    auth: Optional[str] = None


class Ready(BaseModel):
    """The readiness body: `status` is ready or not_ready."""

    model_config = ConfigDict(extra="allow")
    status: str


SUCCESS_MODELS = {
    ("post", "/api/prerequisites/analyze"): Analysis,
    ("get", "/api/prerequisites/jobs/{job_id}"): Job,
    ("delete", "/api/prerequisites/jobs/{job_id}"): Job,
    ("post", "/api/prerequisites/sessions/{session_id}/studied"): Progress,
    ("delete", "/api/prerequisites/sessions/{session_id}/studied"): Progress,
    ("post", "/api/prerequisites/sessions/{session_id}/known"): Progress,
    ("delete", "/api/prerequisites/sessions/{session_id}/known"): Progress,
    ("get", "/api/session"): SessionList,
    ("get", "/api/session/{session_id}"): SessionView,
    ("delete", "/api/session/{session_id}"): SessionDeleted,
    ("get", "/api/session/{session_id}/reading-list"): ReadingList,
    ("get", "/api/session/{session_id}/evidence"): Evidence,
    ("post", "/api/session/{session_id}/plan-start"): Calendar,
    ("get", "/api/session/{session_id}/calendar"): Calendar,
    ("get", "/api/session/{session_id}/quiz/question"): Quiz,
    ("post", "/api/session/{session_id}/quiz/report"): Quiz,
    ("get", "/api/session/{session_id}/diagnostic/question"): Quiz,
    ("post", "/api/session/{session_id}/diagnostic/answer"): Quiz,
    ("get", "/api/session/{session_id}/adaptive-plan/assessment"): Adaptive,
    ("get", "/api/session/{session_id}/adaptive-plan"): Adaptive,
    ("post", "/api/session/{session_id}/adaptive-plan/confirm"): Adaptive,
    ("post", "/api/session/{session_id}/adaptive-plan/override"): Adaptive,
    ("post", "/api/session/{session_id}/quiz/reveal"): Quiz,
    ("get", "/api/session/{session_id}/paper-quiz"): Quiz,
    ("post", "/api/session/{session_id}/paper-quiz/answer"): Quiz,
    ("post", "/api/session/{session_id}/paper-quiz/reveal"): Quiz,
    ("post", "/api/session/{session_id}/paper-quiz/outcome"): Quiz,
    ("post", "/api/session/{session_id}/quiz/outcome"): Quiz,
    ("post", "/api/session/{session_id}/suggestions/dismiss"): Suggestions,
    ("delete", "/api/session/{session_id}/suggestions/dismiss"): Suggestions,
    ("get", "/api/session/{session_id}/quiz/progress"): Quiz,
    ("post", "/api/session/{session_id}/question"): Answer,
    ("get", "/api/profiles"): Profiles,
    ("get", "/api/profiles/{name}"): Profile,
    ("patch", "/api/profiles/{name}"): Profile,
    ("delete", "/api/profiles/{name}"): ProfileDeleted,
    ("get", "/api/profiles/{name}/export"): ProfileExport,
    ("post", "/api/profiles/{name}/attempt-log"): AttemptLogExport,
    ("get", "/api/profiles/{name}/trajectory"): Trajectory,
    ("get", "/api/profiles/{name}/consent"): LearnerConsent,
    ("put", "/api/profiles/{name}/consent"): LearnerConsent,
    ("delete", "/api/profiles/{name}/consent"): LearnerConsent,
    ("post", "/api/profiles/{name}/import"): Profile,
    ("get", "/api/review"): Review,
    ("get", "/api/review/question"): Review,
    ("post", "/api/review/answer"): Review,
    ("post", "/api/review/grade"): Review,
    ("get", "/api/review/schedule"): Review,
    ("post", "/api/curriculum"): Curriculum,
    ("get", "/api/custom-concepts"): CustomConcepts,
    ("post", "/api/custom-concepts"): CustomConcepts,
    ("delete", "/api/custom-concepts"): CustomConcepts,
    ("post", "/api/custom-concepts/prerequisites"): CustomConcepts,
    ("delete", "/api/custom-concepts/prerequisites"): CustomConcepts,
    ("post", "/api/custom-concepts/prerequisites/verify"): CustomConcepts,
    ("get", "/api/me/export"): MyExport,
    ("delete", "/api/me/data"): MyErased,
    ("get", "/health"): Health,
    ("get", "/ready"): Ready,
}
