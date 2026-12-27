"""The learning-session package.

Its exported names live in submodules; importing them all eagerly would slow every CLI run and server
start, though PreReqAI itself only needs `session_manager`. Names are therefore imported on first use (PEP 562), so
`from backend.session import X` and `backend.session.X` keep working unchanged.
"""
from importlib import import_module

from .learning_session import LearningSession
from .session_manager import SessionManager

session_manager = SessionManager()

# exported name -> (submodule, name inside it)
_EXPORTS = {
    'TutorMode': ('tutor_mode', 'TutorMode'),
    'LearningIntent': ('learning_intent', 'LearningIntent'),
    'WorkflowType': ('workflow_type', 'WorkflowType'),
    'WorkflowMemory': ('workflow_memory', 'WorkflowMemory'),
    'WorkflowRecord': ('workflow_memory', 'WorkflowRecord'),
    'LearningGap': ('learning_gap', 'LearningGap'),
    'LearningRecommendation': ('learning_recommendation', 'LearningRecommendation'),
    'LearningQuestion': ('learning_question', 'LearningQuestion'),
    'QuestionManager': ('question_manager', 'QuestionManager'),
    'RetrievedContext': ('context_retriever', 'RetrievedContext'),
    'ContextRetriever': ('context_retriever', 'ContextRetriever'),
    'ContextManager': ('context_manager', 'ContextManager'),
}


def __getattr__(name):
    try:
        module, attribute = _EXPORTS[name]
    except KeyError:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from None
    value = getattr(import_module(f".{module}", __name__), attribute)
    globals()[name] = value  # later lookups skip __getattr__
    return value


def __dir__():
    return sorted({*globals(), *_EXPORTS})
