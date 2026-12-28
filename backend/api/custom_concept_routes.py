"""The learner's custom concepts: list, confirm and forget (see backend/custom_concepts.py). A concept is added only by this explicit request."""
from fastapi import APIRouter

from backend import custom_concepts
from backend.api.workflow_result import StrictRequest, failure_response, success_body

router = APIRouter(prefix="/api/custom-concepts", tags=["custom concepts"])


class NewConcept(StrictRequest):
    name: str
    aliases: list[str] = []
    definition: str = ""


def _client_text(problem):
    """A store problem without the path of the server's own file; the command line, which reads the user's file, keeps it."""
    path = custom_concepts.store_path()
    return str(problem).replace(f" {path}", "") if path else str(problem)


@router.get("")
def list_custom_concepts():
    concepts, problem = custom_concepts.load()
    return success_body("Custom Concepts", "custom_concepts", concepts=concepts, warnings=[_client_text(problem)] if problem else [])


@router.post("")
def confirm_custom_concept(body: NewConcept):
    try:
        concept = custom_concepts.add(body.name, body.aliases, body.definition)
    except custom_concepts.CustomConceptError as error:
        return failure_response(422, "custom_concepts", _client_text(error), hint="Use a new name of 3 to 80 letters, digits, spaces or hyphens, and set PREREQAI_PROFILE_DIR or PREREQAI_CUSTOM_CONCEPTS.")
    return success_body("Custom Concepts", "custom_concepts", concept=concept, note="It is used the next time a paper is analysed; it has no prerequisites until you confirm some the paper states.")


class NewPrerequisite(StrictRequest):
    concept: str
    prerequisite: str
    quote: str = ""  # the paper's sentence that states it
    page_number: int | None = None
    section: str = ""
    session_id: str | None = None  # the paper session whose text the quote is checked against; without it the edge is stored as unverified and no plan uses it


def _paper_of(session_id):
    from backend.session import session_manager

    session = session_manager.get(session_id)
    paper = getattr(session, "paper", None) if session else None
    if paper is None:
        raise custom_concepts.CustomConceptError(f"session {session_id!r} was not found, so the quote cannot be checked against its paper")
    return paper


class VerifyPrerequisite(StrictRequest):
    concept: str
    prerequisite: str
    session_id: str


@router.post("/prerequisites/verify")
def verify_custom_prerequisite(body: VerifyPrerequisite):
    """Check a stored, unverified prerequisite's quote against a paper session; once it is an exact sentence of that paper the edge is verified and enters plans."""
    try:
        edge = custom_concepts.verify_prerequisite(body.concept, body.prerequisite, _paper_of(body.session_id), body.session_id)
    except custom_concepts.CustomConceptError as error:
        return failure_response(422, "custom_concepts", _client_text(error), hint="The quote must be one whole sentence of the paper, on the page given.")
    return success_body("Custom Concepts", "custom_concepts", prerequisite=edge, note="It is verified and part of the plan the next time a paper is analysed.")


@router.post("/prerequisites")
def confirm_custom_prerequisite(body: NewPrerequisite):
    """Confirm that a custom concept needs a registry concept or subject, with the paper's sentence: only then does it enter a plan."""
    try:
        paper = _paper_of(body.session_id) if body.session_id else None
        edge = custom_concepts.add_prerequisite(body.concept, body.prerequisite, body.quote, body.page_number, body.section, paper=paper, session_id=body.session_id or "")
    except custom_concepts.CustomConceptError as error:
        return failure_response(422, "custom_concepts", _client_text(error), hint="Confirm the concept first, then a prerequisite PreReqAI has study material for; with a session_id the quote must be a sentence of that paper.")
    note = "It is verified against the paper and part of the plan the next time a paper is analysed." if edge["verified"] else "It is stored as unverified: no plan uses it until POST /api/custom-concepts/prerequisites/verify checks its quote against a paper."
    return success_body("Custom Concepts", "custom_concepts", prerequisite=edge, note=note)


@router.delete("/prerequisites")
def forget_custom_prerequisite(concept: str, prerequisite: str):
    try:
        removed = custom_concepts.remove_prerequisite(concept, prerequisite)
    except custom_concepts.CustomConceptError as error:
        return failure_response(422, "custom_concepts", _client_text(error))
    if not removed:
        return failure_response(404, "custom_concepts", f"{prerequisite!r} is not a confirmed prerequisite of {concept!r}.", hint="GET /api/custom-concepts lists them.")
    return success_body("Custom Concepts", "custom_concepts", removed={"concept": concept, "prerequisite": prerequisite})


@router.delete("")
def forget_custom_concept(name: str):
    try:
        removed = custom_concepts.remove(name)
    except custom_concepts.CustomConceptError as error:
        return failure_response(422, "custom_concepts", _client_text(error))
    if not removed:
        return failure_response(404, "custom_concepts", f"{name!r} is not a confirmed custom concept.", hint="GET /api/custom-concepts lists them.")
    return success_body("Custom Concepts", "custom_concepts", removed=name)
