"""Learner profile management: list, show, change, export, import and delete profiles (see backend/learner_profile.py and docs/learner-profile-format.md).
Everything needs PREREQAI_PROFILE_DIR; each name is its own file, so profiles never mix. A profile that cannot be read is reported (409) and never changed."""

import json

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import Field

from backend import learner_consent, learner_profile, mastery_model, spaced_review
from backend.filelock import locked
from backend.api.workflow_result import StrictRequest, failure_response, success_body

router = APIRouter(prefix="/api/profiles", tags=["Learner profiles"])


def _document_reveals(raw):
    """The well-formed reveals of an imported document ({} when it has none, which older exports do not)."""
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return {}
    return learner_profile._reveals(data.get("reveals")) if isinstance(data, dict) else {}
_NAME_HINT = "A profile name is 1 to 64 letters, digits, hyphens or underscores."


class ProfileUpdate(StrictRequest):
    add_known: list[str] = Field(default_factory=list, description="concepts to mark as known")
    add_studied: list[str] = Field(default_factory=list, description="concepts to mark as studied (a known concept stays known)")
    forget: list[str] = Field(default_factory=list, description="concepts to remove from known and studied, so they no longer shape plans")
    forget_quiz: list[str] = Field(default_factory=list, description="concepts whose quiz history is deleted (mastery is never touched otherwise)")


def _located(name):
    """(path, None) for a valid name with profiles enabled, else (None, failure response)."""
    directory = learner_profile.configured_directory()
    if not directory:
        return None, failure_response(404, "profiles", f"Learner profiles are off: {learner_profile.PROFILE_DIR_ENV} is not set.",
                                      hint=f"Start the server with {learner_profile.PROFILE_DIR_ENV}=/some/private/dir.")
    path = learner_profile.profile_path(directory, name)
    if path is None:
        return None, failure_response(422, "profiles", f"Invalid profile name {name!r}.", hint=_NAME_HINT)
    return path, None


def _summary(path):
    profile, problem = learner_profile.load_full(path)
    if problem:
        return {"name": path.stem, "readable": False, "problem": problem}
    queue = spaced_review.queue(profile["quiz"], spaced_review.now())
    return {"name": path.stem, "readable": True, "known": len(profile["known"]), "studied": len(profile["studied"]), "questions": len(profile["quiz"]), "due": len(queue["due"])}


def _detail(path):
    profile, problem = learner_profile.load_full(path)
    if problem:
        return None, failure_response(409, "profiles", problem, hint="Repair or delete the file by hand; PreReqAI never overwrites a profile it cannot read.")
    queue = spaced_review.queue(profile["quiz"], spaced_review.now())
    learner_profile.conceal_cloze(profile["quiz"], queue["due"], queue["upcoming"])  # a cloze question's concept is its answer
    mastery_rows = learner_profile.mastery(profile["quiz"])
    return {"name": path.stem, "format": learner_profile.FORMAT, "schema_version": learner_profile.SCHEMA_VERSION, "known": profile["known"], "studied": profile["studied"],
            "mastery": mastery_rows, "mastery_graph": learner_profile.mastery_graph_view(mastery_rows), "retention": mastery_model.learner_retention(learner_profile.concept_evidence(profile["quiz"]).values()), "confusions": learner_profile.confusion_pairs(profile["quiz"]), "reviews": {"due": queue["due"], "upcoming": queue["upcoming"]}}, None


@router.get("")
def list_profiles():
    """The profiles on this server, each with counts (known, studied, questions, due reviews); an unreadable one is listed with its problem."""
    path, failure = _located(None)
    if failure:
        return failure
    return success_body("Learner Profiles", "profiles", profiles=[_summary(path.parent / f"{name}.json") for name in learner_profile.profile_names(path.parent)])


@router.get("/{name}")
def show_profile(name: str):
    """One profile: known and studied concepts, quiz mastery per concept and the reviews due or coming up. A name with no file yet is 404."""
    path, failure = _located(name)
    if failure:
        return failure
    if not path.exists():
        return failure_response(404, "profiles", f"There is no profile named {name!r}.", hint="A profile is created by analysing a paper with it, by PATCH, or by import.")
    detail, failure = _detail(path)
    return failure or success_body("Learner Profile", "profile", **detail)


@router.get("/{name}/trajectory")
def profile_trajectory(name: str):
    """The learner's own mastery progression per concept: the estimate (ability, with its 90% interval) after each dated assessed answer. Concepts with no dated answer say so (`history`: none or sparse); nothing is invented."""
    path, failure = _located(name)
    if failure:
        return failure
    if not path.exists():
        return failure_response(404, "profiles", f"There is no profile named {name!r}.", hint="A profile is created by analysing a paper with it, by PATCH, or by import.")
    profile, problem = learner_profile.load_full(path)
    if problem:
        return failure_response(409, "profiles", problem, hint="Repair or delete the file by hand; PreReqAI never overwrites a profile it cannot read.")
    return success_body("Mastery Trajectory", "trajectory", profile=path.stem, concepts=learner_profile.mastery_trajectory(profile["quiz"]))


@router.patch("/{name}")
def change_profile(name: str, body: ProfileUpdate):
    """Mark concepts known or studied, forget concepts, or delete quiz history, atomically. Concept names must be ones PreReqAI knows (any spelling of case, spaces,
    hyphens). Nothing else of the profile changes; an invalid name changes nothing."""
    path, failure = _located(name)
    if failure:
        return failure
    try:
        _, notes = learner_profile.update_profile(path, body.add_known, body.add_studied, body.forget, body.forget_quiz)
    except learner_profile.ProfileInputError as error:
        return failure_response(422, "profiles", str(error), hint="Use concept names from the study plan or the registry, such as Linear Algebra.")
    except learner_profile.ProfileError as error:
        return failure_response(409, "profiles", str(error), hint="Repair or delete the file by hand; PreReqAI never overwrites a profile it cannot read.")
    except OSError as error:
        return failure_response(500, "profiles", f"The profile could not be saved ({getattr(error, 'strerror', None) or error}); the previous profile is unchanged.")
    detail, failure = _detail(path)
    return failure or success_body("Learner Profile", "profile", warnings=notes, **detail)


@router.get("/{name}/export")
def export_profile(name: str):
    """The profile as a portable file: the JSON document described in docs/learner-profile-format.md (version 1 files are exported as version 2)."""
    path, failure = _located(name)
    if failure:
        return failure
    if not path.exists():
        return failure_response(404, "profiles", f"There is no profile named {name!r}.")
    profile, problem = learner_profile.load_full(path)
    if problem:
        return failure_response(409, "profiles", problem, hint="Repair or delete the file by hand; PreReqAI never overwrites a profile it cannot read.")
    reveals = learner_profile.load_reveals(path)
    document = {"format": learner_profile.FORMAT, "schema_version": learner_profile.SCHEMA_VERSION, **profile, **({"reveals": reveals} if reveals else {})}
    return JSONResponse(document, headers={"Content-Disposition": f'attachment; filename="{path.stem}.prereqai-profile.json"'})


class AttemptLogRequest(StrictRequest):
    salt: str | None = Field(default=None, max_length=256, description="a salt of your choosing for reproducible pseudonyms (kept out of the URL and the file); omit it for a fresh random salt per export")
    provenance: str = Field(default="unknown", pattern="^(real|synthetic|unknown)$", description="what the answers are; `real` needs provenance_evidence")
    provenance_evidence: str = Field(default="", max_length=2000, description="how the answers were collected (source), recorded in the file")


class ConsentRequest(StrictRequest):
    statement: str = Field(min_length=10, max_length=2000, description="what the learner agreed to")
    expires_days: int | None = Field(default=None, ge=1, le=3650, description="consent lapses after this many days; omit for no expiry")


@router.get("/{name}/consent")
def get_consent(name: str):
    """The learner's consent to research export of their attempts: state none, granted, revoked, expired or invalid."""
    path, failure = _located(name)
    if failure:
        return failure
    return success_body("Learner Consent", "consent", **learner_consent.status(path.parent, path.stem))


@router.put("/{name}/consent")
def give_consent(name: str, body: ConsentRequest):
    """Record the learner's consent (bound to this learner and the attempt-log export purpose). It excludes nothing already downloaded and can be withdrawn with DELETE."""
    path, failure = _located(name)
    if failure:
        return failure
    if not path.exists():
        return failure_response(404, "profiles", f"There is no profile named {name!r}.")
    learner_consent.grant(path.parent, path.stem, body.statement, body.expires_days)
    return success_body("Learner Consent", "consent", **learner_consent.status(path.parent, path.stem))


@router.delete("/{name}/consent")
def withdraw_consent(name: str):
    """Withdraw consent: the learner is excluded from every later export (a file already downloaded cannot be recalled). The withdrawal stays in the record's history."""
    path, failure = _located(name)
    if failure:
        return failure
    if not learner_consent.revoke(path.parent, path.stem):
        return failure_response(404, "profiles", f"There is no consent record for {name!r}.")
    return success_body("Learner Consent", "consent", **learner_consent.status(path.parent, path.stem))


@router.post("/{name}/attempt-log")
def export_attempt_log(name: str, body: AttemptLogRequest):
    """The profile's graded answers as a pseudonymised attempt log (prereqai-attempt-log v1) that `python -m backend.prereqai_eval --predictive --log FILE` reads as it is. Needs API authentication to be on; the
    profile is the caller's own (a named token only reaches the profiles of its own principal, see backend/principal.py). The learner's name becomes a keyed pseudonym: pseudonymised, NOT anonymous."""
    from backend import api_auth
    from backend.prereqai_eval import predictive

    if not api_auth.auth_on():
        return failure_response(403, "profiles", "Exporting a learner's attempts needs API authentication to be on.", hint="Start the server with PREREQAI_API_TOKENS=name:token (one token per learner), or use the command line: python -m backend.prereqai_eval --export-log.")
    path, failure = _located(name)
    if failure:
        return failure
    if not path.exists():
        return failure_response(404, "profiles", f"There is no profile named {name!r}.")
    if body.provenance == "real" and not body.provenance_evidence.strip():
        return failure_response(422, "profiles", "provenance real needs provenance_evidence.", hint="Say how the answers were collected.")
    consent = None
    if body.provenance == "real":
        state = learner_consent.status(path.parent, path.stem)
        if not state["valid"]:
            return failure_response(403, "profiles", f"This learner has no valid consent for research export (state: {state['state']}).", hint="Record it with PUT /api/profiles/{name}/consent; a statement typed into this request is not accepted.")
        consent = {"statement": state["statement"], "recorded_on": state["granted_at"][:10]}
    profile, problem = learner_profile.load_full(path)
    if problem:
        return failure_response(409, "profiles", problem, hint="Repair or delete the file by hand; PreReqAI never overwrites a profile it cannot read.")
    try:
        document = predictive.export_documents([(path.stem, profile)], body.provenance, body.provenance_evidence, body.salt, consent)
    except predictive.LogError as error:
        return failure_response(422, "profiles", str(error), hint="Check the consent record and the provenance.")
    if not document["events"] and document["export"].get("excluded_imported_questions"):
        return failure_response(422, "profiles", "Every assessed answer in this profile was imported, not collected here, so none can be exported as real.", hint="Export with another provenance, or answer questions in PreReqAI first.")
    if not document["events"]:
        return failure_response(404, "profiles", "The profile has no assessed answers to export.", hint="Answer graded questions first.")
    return JSONResponse(document, headers={"Content-Disposition": f'attachment; filename="{path.stem}.attempt-log.json"', "Cache-Control": "no-store"})


@router.post("/{name}/import")
async def import_profile(name: str, request: Request, replace: bool = False):
    """Create the profile from an exported document (version 1 or 2). An existing profile is not overwritten unless `replace=true`; an invalid or newer document changes nothing. Every question with
    assessed answers is tagged `imported_at` (learner_profile.mark_imported): those answers keep counting for the learner's own plans and mastery, but a research export with provenance real leaves them out."""
    path, failure = _located(name)
    if failure:
        return failure
    raw = await request.body()
    if len(raw) > learner_profile.MAX_BYTES:
        return failure_response(422, "profiles", f"The document is larger than {learner_profile.MAX_BYTES} bytes.")
    try:
        profile = learner_profile.parse_full(raw)
        learner_profile.validate_imported(profile["quiz"])
    except learner_profile.ProfileError as error:
        return failure_response(422, "profiles", f"The document cannot be imported: {error}", hint="Send a document exported by PreReqAI.")
    with locked(path):
        if path.exists() and not replace:
            return failure_response(409, "profiles", f"A profile named {name!r} already exists.", hint="Send replace=true to overwrite it, or import under another name.")
        try:
            reveals = {**learner_profile.load_reveals(path), **_document_reveals(raw)}  # the document's reveals restored; a reveal the replaced profile holds is kept, so the window never reopens
            learner_profile.save(path, profile["known"], profile["studied"], learner_profile.mark_imported(profile["quiz"], spaced_review.now()), reveals=reveals)
        except OSError as error:
            return failure_response(500, "profiles", f"The profile could not be saved ({getattr(error, 'strerror', None) or error}).")
    detail, failure = _detail(path)
    return failure or success_body("Learner Profile", "profile", **detail)


@router.delete("/{name}")
def delete_profile(name: str, confirm: bool = False):
    """Delete a whole profile (known, studied and quiz history) for good; `confirm=true` is required."""
    path, failure = _located(name)
    if failure:
        return failure
    if not confirm:
        return failure_response(422, "profiles", "Deleting a profile cannot be undone.", hint="Send confirm=true to delete it.")
    if not path.exists() and not learner_profile.backup_files(path):  # a backup left behind by an earlier deletion can still be deleted
        return failure_response(404, "profiles", f"There is no profile named {name!r}.")
    try:
        learner_profile.remove_profile(path)
    except OSError as error:
        return failure_response(500, "profiles", f"The profile could not be deleted completely ({getattr(error, 'strerror', None) or error}).", hint="Try again; nothing is reported deleted while a copy is left.")
    learner_consent.erase(path.parent, path.stem)  # a deleted learner's consent record goes with the profile
    from backend import review_servings

    review_servings.erase(path.parent, path.stem)  # and so do its open review servings
    return success_body("Learner Profile", "profile", name=name, deleted=True)
