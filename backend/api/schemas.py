"""Typed success bodies for the learner endpoints, documented in /openapi.json (the committed snapshot is backend/openapi_snapshot.json).

Every success body is the shared envelope `SuccessEnvelope` (status, feature, stage, warnings) plus the keys of its endpoint. The models are documentation and contract: they are attached to the OpenAPI document and
checked against real responses by the contract tests, not applied to responses at run time (a body is never reshaped, filtered or refused because a model changed), and every model allows extra keys, so adding a key to a response is
compatible. Failures share `FailureEnvelope` (backend/api/workflow_result.py).
Regenerate the snapshot after an intended API change with: python -m backend.openapi_contract"""
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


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
    progress_percent: float
    ready_to_read: bool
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
    concept: Optional[str] = None
    question_id: Optional[str] = None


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
Job = _model("JobResponse", "An analysis job's state; the finished report is under `result`.", feature=(Optional[str], "analysis"), job_id=(Optional[str], None), state=(Optional[str], None))
Analysis = _model("AnalysisResponse", "A finished analysis: the report and the session that holds it.", session_id=(Optional[str], None), report=(Optional[dict], None))
ReadingList = _model("ReadingListResponse", "Prerequisite readings for an analysis.", session_id=(str, ...), reading_list=(list[ReadingItem], ...))
Evidence = _model("EvidenceResponse", "Where the paper supports each concept.", session_id=(str, ...), evidence=(list[ConceptEvidence], ...))
Calendar = _model("CalendarResponse", "The study calendar of an analysis.", session_id=(str, ...), plan_start=(Optional[str], None))
Quiz = _model("QuizResponse", "A quiz question, its verdict or the learner's progress.", session_id=(Optional[str], None), progress=(Optional[QuizProgress], None))
Adaptive = _model("AdaptivePlanResponse", "The adaptive study plan and what it is based on.", session_id=(Optional[str], None), adaptation_confirmed=(Optional[bool], None), overrides=(Optional[dict[str, Any]], None), plan=(Optional[list[PlanStep]], None))
Suggestions = _model("SuggestionsResponse", "Concepts the learner may already know.", session_id=(str, ...), concept=(str, ...), dismissed=(bool, ...), suggest_known=(list[str], Field(default_factory=list)))
Answer = _model("TutorAnswerResponse", "An answer to a learner's question about the paper.", answer=(Optional[Any], None))
Profiles = _model("ProfilesResponse", "The learner profiles this server keeps.", profiles=(list[ProfileRow], ...))
Profile = _model("ProfileResponse", "One learner profile: what the learner knows, has studied and answered.", name=(str, ...), known=(Optional[list[str]], None), studied=(Optional[list[str]], None), schema_version=(Optional[int], None))
ProfileExport = _model("ProfileExportResponse", "A learner profile as an importable document (it carries no profile name: the importer chooses one).", format=(Optional[str], None), schema_version=(Optional[int], None),
                      known=(Optional[list[str]], None), studied=(Optional[list[str]], None))
ProfileDeleted = _model("ProfileDeletedResponse", "A learner profile was deleted.", name=(str, ...), deleted=(bool, True))
Review = _model("ReviewResponse", "Spaced review: the due queue, a question, a graded answer or the schedule.", profile=(str, ...), question_id=(Optional[str], None), due=(Optional[list[ReviewItem]], None), upcoming=(Optional[list[ReviewItem]], None), next_review=(Optional[str], None))
Curriculum = _model("CurriculumResponse", "A combined plan for several analyses.")
CustomConcepts = _model("CustomConceptsResponse", "The learner's confirmed custom concepts and prerequisites.", concepts=(Optional[list], None), store=(Optional[str], None), removed=(Optional[Any], None))
MyExport = _model("MyDataExportResponse", "Everything the API can read for the authenticated learner.", format=(Optional[str], None), profiles=(list, Field(default_factory=list)), sessions=(list, Field(default_factory=list)),
                  custom_concepts=(Any, None), truncated=(list, Field(default_factory=list)))
MyErased = _model("MyDataErasedResponse", "What an erase removed, by kind.", removed=(dict, ...))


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
    ("get", "/api/me/export"): MyExport,
    ("delete", "/api/me/data"): MyErased,
    ("get", "/health"): Health,
    ("get", "/ready"): Ready,
}
