import time
from dataclasses import dataclass, field
from uuid import uuid4

from backend.models import Paper

from backend.interaction import (
    InteractionHistory,
)

from backend.navigation import (
    NavigationHistory,
    NavigationResult,
)

from .context_retriever import RetrievedContext
from .learning_gap import LearningGap
from .learning_recommendation import LearningRecommendation
from .workflow_memory import WorkflowMemory


@dataclass
class LearningSession:

    session_id: str = field(
        default_factory=lambda: str(uuid4())
    )

    paper_title: str = ""

    report: dict = field(default_factory=dict)

    paper: Paper | None = None

    active_concept: str | None = None

    current_context: RetrievedContext | None = None

    conversation_history: list[dict] = field(
        default_factory=list
    )

    learning_gaps: list[LearningGap] = field(
        default_factory=list
    )

    recommendations: list[LearningRecommendation] = field(
        default_factory=list
    )

    workflow_memory: WorkflowMemory = field(
        default_factory=WorkflowMemory,
    )

    interaction_history: InteractionHistory = field(
        default_factory=InteractionHistory,
    )

    navigation_history: NavigationHistory = field(
        default_factory=NavigationHistory,
    )

    last_navigation: NavigationResult | None = None

    status: str = "active"

    created_at: float = field(default_factory=time.time)

    # Interactive quiz (backend.tutor.quiz_session): attempts recorded so far, and the served questions still awaiting their outcome.
    quiz_attempts: list = field(default_factory=list)

    quiz_pending: dict = field(default_factory=dict)

    # The name of the learner profile this session was analysed with (None without one): quiz outcomes are remembered in it for spaced review.
    profile: str | None = None

    # The day (YYYY-MM-DD, UTC) the learner's plan began: the base of the missed-day report of the study calendar. None in a session saved before it existed; created_at then gives it.
    plan_start: str | None = None

    # Counts the saves of this session (0 in a file written before it existed): a worker that saves over a file whose version moved on merges instead of overwriting (see session_merge).
    version: int = 0

    def plan_start_date(self):
        """The plan's start as a date: the saved one, else the day the session was created."""
        import datetime

        try:
            return datetime.date.fromisoformat(self.plan_start) if self.plan_start else datetime.datetime.fromtimestamp(self.created_at, datetime.timezone.utc).date()
        except (TypeError, ValueError, OSError):
            return datetime.datetime.now(datetime.timezone.utc).date()

    # Concepts the learner has said "no, I do not know this yet" to when they were suggested as already known (quiz_session.known_suggestions): not suggested again for this session.
    dismissed_suggestions: list = field(default_factory=list)

    # The principal (backend/principal.py) whose request created or restored this session: the key of learner isolation (SessionManager.get answers None to every other principal). In memory only: the codec never
    # writes a field marked transient, because a saved session's owner is the folder it is in.
    owner: str = field(default="", repr=False, compare=False, metadata={"transient": True})

    # The format of the saved file (see SessionManager.SCHEMA_VERSION). A file written before versions existed has no such attribute, so it
    # reads this class default: 1, the legacy format.
    schema_version: int = 1
