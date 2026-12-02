"""The learner's own data: GET /api/me/export and DELETE /api/me/data?confirm=true (backend/account_data.py). Both act on the authenticated learner's storage only."""
from fastapi import APIRouter

from backend import account_data
from backend.api.workflow_result import failure_response, success_body

router = APIRouter(prefix="/api/me", tags=["Learner data"])


@router.get("/export")
def export_my_data():
    """Everything PreReqAI holds for the authenticated learner that the API can read: profiles with their quiz history, session summaries and custom concepts. Bounded in size; `truncated` names any list that was cut short."""
    return success_body("Learner Data", "export", **account_data.export_data())


@router.delete("/data")
def erase_my_data(confirm: bool = False):
    """Delete the authenticated learner's sessions, profiles, custom concepts, running and finished jobs and cached analyses for good. `confirm=true` is required. Repeating it is safe (it then removes nothing)."""
    if not confirm:
        return failure_response(422, "account", "Erasing your data cannot be undone.", hint="Send confirm=true to erase it.")
    return success_body("Learner Data", "erased", removed=account_data.erase_data())
