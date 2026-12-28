import json
import re
import math
import os
import tempfile
from typing import Any, cast
from pathlib import Path

from fastapi import (
    APIRouter,
    UploadFile,
    File,
    Form,
    Header,
)

from backend.study_plan_markdown import hours_per_day_from_plan, is_saved_plan, known_from_plan, resume_mismatch_warning, studied_from_plan
from starlette.concurrency import run_in_threadpool

from fastapi.responses import (
    JSONResponse,
)

from backend.api.session_routes import (
    session_not_found,
)

from backend import learner_profile
from backend.api.workflow_result import (
    HTTP_STATUS,
    failure_response,
    SUCCESS,
    limit_exceeded_body,
    REQUEST_FAILURES,
    ANALYSIS_FAILURES,
)

from backend.ingestion.research_source_detector import (
    ResearchSourceDetector,
)

from backend.platform import (
    platform,
)

from backend.prerequisites.study_time_estimator import parse_hours_per_day

router = APIRouter(
    prefix="/api/prerequisites",
    tags=["Prerequisite Explorer"],
    responses=REQUEST_FAILURES,
)

pipeline = platform.analysis


# Far above any real paper; it only stops an upload from filling the disk. (The CLI's
# --max-file-mb is the adjustable equivalent.) Over the limit is the same
# `limit_exceeded` outcome (HTTP 413) the analysis limits already produce.
MAX_UPLOAD_BYTES = 100 * 1024 * 1024

_CHUNK_BYTES = 1024 * 1024
MAX_CONCEPT_NAME_CHARS = 200  # no concept name comes close; a longer `known`/`studied` entry is a mistake, and the warnings echo each name back
_MAX_PLAN_BYTES = 1024 * 1024  # a saved plan is a few KB of Markdown


def _hide_server_path(outcome: dict, temp_path: str, name: str) -> dict:
    """Error text names the upload by its own file name, not the server's temporary copy."""

    for holder in (outcome, outcome.get("error")):

        if isinstance(holder, dict):

            for key in ("detail", "message", "hint"):

                if isinstance(holder.get(key), str):

                    holder[key] = _SERVER_PATH.sub("<path>", _QUOTED_PATH.sub(r"\g<quote><path>\g<quote>", holder[key].replace(temp_path, name)))  # any other file path a library names is the server's, not the client's (code scanning alert 2, 28 Dec 2026)

    return outcome


_QUOTED_PATH = re.compile(r"(?P<quote>['\"])(?!/api/)(?:[A-Za-z]:\\|/)[^'\"\n]*[/\\][^'\"\n]*(?P=quote)")  # a quoted path is replaced whole, whatever its folder names hold
_SERVER_PATH = re.compile(r"(?<![\w:/.])(?!/api/)(?:[A-Za-z]:\\|/)(?:(?:[\w.\-]+|[\w\-]+(?: [\w\-]+){1,3})[/\\])+[\w.\-]+")  # an absolute path of at least two parts; a URL's "//host/path" and a bare "/api/..." route are not matched


# The platform words known/studied warnings with these names; an HTTP client sent form fields, not command-line flags.
HTTP_FIELD_LABELS = ("`known`", "`studied`")


def _server_limits():
    """The AnalysisLimits PREREQAI_MAX_ANALYSIS_SECONDS asks for, so one pathological paper cannot hold an HTTP worker
    forever (the CLI has --max-seconds); None, the default, when it is unset, blank, not a positive number or not finite."""
    try:
        seconds = float(os.environ.get("PREREQAI_MAX_ANALYSIS_SECONDS", "").strip())
    except ValueError:
        return None
    if not math.isfinite(seconds) or seconds <= 0:
        return None
    from backend.platform import AnalysisLimits

    return AnalysisLimits(max_seconds=seconds)


def _guard_upload(path):
    """The structured response for an upload the isolated PDF worker could not handle (see backend/ingestion/pdf_guard.py), or None."""
    from backend.api.workflow_result import failure_body, timeout_body
    from backend.ingestion.pdf_guard import PdfGuardError, guard_pdf

    try:
        guard_pdf(path)
    except PdfGuardError as error:
        hint = "Nothing was kept. Try a smaller or undamaged PDF."
        if error.kind == "timeout":
            return timeout_body("ingestion", error.message, hint=hint)
        if error.kind in ("too_many_pages", "resource_exhausted"):
            return limit_exceeded_body("ingestion", error.message, hint=hint)
        return failure_body("ingestion", error.message, hint=hint)
    return None


def _analyze_upload(paper: UploadFile, known: list[str], studied: list[str], diagnostics: bool = False, hours_per_day=None) -> dict:
    """Blocking work (copy the upload, run the analysis): called off the event loop."""

    temp_file = tempfile.NamedTemporaryFile(
        suffix=".pdf",
        delete=False,
    )

    temp_path = temp_file.name

    # The copy is inside the try, so a failed or interrupted upload never
    # leaves its partial temp file behind.
    try:

        with temp_file:

            copied = 0

            while chunk := paper.file.read(_CHUNK_BYTES):

                copied += len(chunk)

                if copied > MAX_UPLOAD_BYTES:

                    return limit_exceeded_body(
                        "analysis",
                        f"The paper is larger than the limit of {MAX_UPLOAD_BYTES} bytes.",
                        hint="Upload a smaller paper; nothing was kept.",
                    )

                temp_file.write(chunk)

        refused = _guard_upload(temp_path)
        if refused:
            return refused

        from backend.ingestion import isolated_parse

        mode = isolated_parse.ISOLATED.set(True)  # this request's analysis reads the PDF in the worker process
        try:
            outcome = platform.analyze(
                temp_path,
                labels=HTTP_FIELD_LABELS,
                **({'limits': limits} if (limits := _server_limits()) else {}),
                **({'diagnostics': True} if diagnostics else {}),
                **cast(Any, {'known': known} if known else {}),
                **cast(Any, {'studied': studied} if studied else {}),
                **({'hours_per_day': hours_per_day} if hours_per_day is not None else {}),
            )
        finally:
            isolated_parse.ISOLATED.reset(mode)

        return _hide_server_path(outcome, temp_path, Path(paper.filename or "").name or "the uploaded paper")

    finally:

        Path(temp_path).unlink(
            missing_ok=True,
        )


def _analyze_source(source: str, known: list[str], studied: list[str], diagnostics: bool, hours_per_day=None):
    """Analyse an arXiv link, a DOI or a direct PDF link. Only those are accepted: a server file path in `source` must never be read."""

    try:

        detected = ResearchSourceDetector().detect(source)

    except ValueError:

        detected = None

    if detected is None or detected.source_type not in ("arxiv", "doi", "pdf_url"):

        return failure_response(
            422,
            "analysis",
            f"`source` must be an arXiv link, a DOI or a direct https link to a PDF, not: {source}",
            hint="Upload a PDF as `paper` instead.",
        )

    outcome = platform.analyze(
        detected.original_input,
        labels=HTTP_FIELD_LABELS,
        **({'limits': limits} if (limits := _server_limits()) else {}),
        **({'diagnostics': True} if diagnostics else {}),
        **cast(Any, {'known': known} if known else {}),
        **cast(Any, {'studied': studied} if studied else {}),
            **({'hours_per_day': hours_per_day} if hours_per_day is not None else {}),
    )

    if outcome["status"] != SUCCESS:

        return JSONResponse(status_code=HTTP_STATUS[outcome["status"]], content=outcome)

    return outcome


@router.post("/analyze", responses=ANALYSIS_FAILURES)
async def analyze_prerequisites(

    paper: UploadFile | None = File(default=None),
    source: str | None = Form(default=None),
    known: list[str] = Form(default=[]),
    studied: list[str] = Form(default=[]),
    diagnostics: bool = Form(default=False),
    resume: UploadFile | None = File(default=None),
    hours_per_day: str | None = Form(default=None),
    profile: str | None = Form(default=None),
    asynchronous: bool = Form(default=False, alias="async"),
    prefer: str | None = Header(default=None),
):
    """Analyse an uploaded PDF (`paper`) or, instead, an arXiv link or DOI (`source`). `resume` is a plan saved earlier
    (the Markdown from GET /api/session/{id}/plan): its ticked concepts are added to `studied` and its "Already known"
    line to `known`, as `analyze --resume` does."""

    if (paper is None) == (source is None):

        return failure_response(
            422,
            "input",
            "Invalid request: paper: Field required (send exactly one of `paper`, a PDF upload, or `source`, an arXiv link or DOI).",
            hint="Upload the PDF as `paper`, or pass `source` such as https://arxiv.org/abs/1706.03762 or 10.1145/3292500.3330701.",
        )

    too_long = [name for name in (*known, *studied) if len(name) > MAX_CONCEPT_NAME_CHARS]

    if too_long:

        return failure_response(
            422,
            "input",
            f"A `known` or `studied` name is too long ({len(too_long[0])} characters; the limit is {MAX_CONCEPT_NAME_CHARS}).",
            hint="Send concept names as listed in the study plan, one per `known` / `studied` field; nothing was analysed.",
        )

    try:

        hours = parse_hours_per_day(hours_per_day) if hours_per_day is not None else None

    except ValueError as error:

        return failure_response(
            422,
            "input",
            f"Invalid `hours_per_day`: {error}.",
            hint="Send the hours you can study per day as a number above 0 and at most 24, or omit it for the default of 3; nothing was analysed.",
        )

    if resume is not None:

        try:

            text = (await resume.read(_MAX_PLAN_BYTES + 1)).decode("utf-8-sig")  # an editor may have added a BOM

        except UnicodeDecodeError:

            text = ""

        if len(text) > _MAX_PLAN_BYTES or not is_saved_plan(text):

            return failure_response(
                422,
                "input",
                "`resume` is not a study plan saved from PreReqAI (it must be the Markdown from GET /api/session/{id}/plan).",
                hint="Upload the plan file saved earlier; nothing was analysed.",
            )

        known = [*known, *known_from_plan(text)]
        studied = [*studied, *studied_from_plan(text)]
        if hours is None:
            hours = hours_per_day_from_plan(text)  # the saved plan's daily hours, unless the request sets them

    plan_text = text if resume is not None else None

    run, profile_warnings = None, []  # the optional learner profile: only with PREREQAI_PROFILE_DIR, otherwise `profile` is ignored with a note

    if learner_profile.configured_directory():

        path = learner_profile.profile_path(learner_profile.configured_directory(), profile)

        if path is None:

            return failure_response(
                422,
                "input",
                "Invalid `profile`: a profile name is 1 to 64 letters, digits, hyphens or underscores.",
                hint="Choose a simple name such as `default`, or omit `profile`; nothing was analysed.",
            )

        run = learner_profile.ProfileRun(path, known, studied)

        known, studied = run.known, run.studied

    elif profile is not None:

        profile_warnings = [f"`profile` was ignored: persistent learner profiles are off ({learner_profile.PROFILE_DIR_ENV} is not set)."]

    def finish(outcome):

        if isinstance(outcome, dict):

            outcome = run.finish(outcome) if run is not None else outcome

            outcome["warnings"] = [*(outcome.get("warnings") or []), *profile_warnings] if profile_warnings else outcome.get("warnings", [])

        return outcome

    from backend import analysis_slots
    from backend.api.workflow_result import failure_body
    from backend.observability import log_event

    if not analysis_slots.try_acquire():  # every slot is taken: refuse now (no queue, nothing copied), so the client can back off
        log_event("overloaded", level=30, limit=analysis_slots.limit(), active=analysis_slots.active())
        return JSONResponse(status_code=503, headers={"Retry-After": str(analysis_slots.RETRY_AFTER_SECONDS)},
                            content=failure_body("analysis", f"The server is already analysing {analysis_slots.limit()} paper(s) and cannot take another right now.",
                                                 hint=f"Try again in about {analysis_slots.RETRY_AFTER_SECONDS} seconds; nothing was kept."))
    if asynchronous or "respond-async" in (prefer or "").lower():  # the explicit asynchronous path (see backend/analysis_jobs.py): answer 202 with a job id and analyse in the background; without it nothing below changes
        return await _submit_job(paper, source, known, studied, diagnostics, hours, plan_text, finish)
    try:
        return await _analyse_held(paper, source, known, studied, diagnostics, hours, plan_text, finish)
    finally:
        analysis_slots.release()


class _StagedUpload:
    """An upload copied out of the request (which closes its file when it ends) so a background job can read it: `file` and `filename` as `_analyze_upload` expects."""

    def __init__(self, path, filename):
        self.path, self.filename, self.file = path, filename, open(path, "rb")

    def close(self):
        self.file.close()
        Path(self.path).unlink(missing_ok=True)


async def _stage_upload(paper):
    """The upload copied to a temporary file (bounded by MAX_UPLOAD_BYTES; an oversized one is refused here), or a refusal response."""
    handle = tempfile.NamedTemporaryFile(suffix=".upload", delete=False)
    copied = 0
    try:
        with handle:
            while chunk := await paper.read(_CHUNK_BYTES):
                copied += len(chunk)
                if copied > MAX_UPLOAD_BYTES:
                    Path(handle.name).unlink(missing_ok=True)
                    return None, limit_exceeded_body("analysis", f"The paper is larger than the limit of {MAX_UPLOAD_BYTES} bytes.", hint="Upload a smaller paper; nothing was kept.")
                handle.write(chunk)
    except BaseException:
        Path(handle.name).unlink(missing_ok=True)
        raise
    return _StagedUpload(handle.name, paper.filename), None


async def _submit_job(paper, source, known, studied, diagnostics, hours, plan_text, finish):
    """Starts the analysis as a background job holding the slot the caller took, and answers 202 at once. The slot is released, and a staged upload deleted, when the job ends however it ends."""
    from backend import analysis_jobs, analysis_slots

    staged = None
    try:
        if source is None:
            staged, refusal = await _stage_upload(paper)
            if refusal is not None:
                analysis_slots.release()
                return JSONResponse(status_code=HTTP_STATUS.get(refusal.get("status"), 413), content=refusal)
    except BaseException:
        analysis_slots.release()
        raise

    def work():
        if source is not None:
            outcome = _analyze_source(source, known, studied, diagnostics, hours)
            if isinstance(outcome, JSONResponse):  # a refused source: the body it would have been sent with
                return outcome.status_code, json.loads(bytes(outcome.body))
            return 200, _with_request_warnings(finish(outcome), plan_text)
        assert staged is not None  # without a source, the request carried an upload
        outcome = _analyze_upload(staged, known, studied, diagnostics, hours)
        if outcome["status"] != SUCCESS:
            return HTTP_STATUS[outcome["status"]], outcome
        return 200, _with_request_warnings(finish(outcome), plan_text)

    def cleanup():
        try:
            if staged is not None:
                staged.close()
        finally:
            analysis_slots.release()

    job = analysis_jobs.jobs.submit(work, cleanup)
    return JSONResponse(status_code=202, headers={"Location": f"/api/prerequisites/jobs/{job.id}"},
                        content={"status": "accepted", "feature": "analysis", "stage": "queued", "job_id": job.id, "status_url": f"/api/prerequisites/jobs/{job.id}", "hint": "Poll status_url until status is succeeded, failed or cancelled; DELETE it to cancel."})


@router.get("/jobs/{job_id}")
def job_status(job_id: str):
    """The state of an asynchronous analysis: queued, running, succeeded, failed or cancelled, its current pipeline stage and, once it ends, the body the synchronous call would have returned."""
    from backend import analysis_jobs

    job = analysis_jobs.jobs.get(job_id)
    if job is None:
        return failure_response(404, "analysis", "There is no such analysis job (it may have expired or the server restarted).", hint="Submit the paper again.")
    return {"status": "success", "feature": "analysis", **job.view()}


@router.delete("/jobs/{job_id}")
def cancel_job(job_id: str):
    """Asks for an analysis job to stop: it ends at its next pipeline stage as `cancelled` and frees its slot. A job that has finished answers 409 and is left as it is."""
    from backend import analysis_jobs

    job, took_effect = analysis_jobs.jobs.cancel(job_id)
    if job is None:
        return failure_response(404, "analysis", "There is no such analysis job (it may have expired or the server restarted).", hint="Nothing to cancel.")
    if not took_effect:
        return failure_response(409, "analysis", f"The job has already {job.status}.", hint="A finished analysis cannot be cancelled; its session can be deleted instead.")
    return JSONResponse(status_code=202, content={"status": "accepted", "feature": "analysis", "stage": job.stage or "queued", **job.view()})


async def _analyse_held(paper, source, known, studied, diagnostics, hours, plan_text, finish):
    """The analysis of an upload or a source, run while the caller holds one of the server's analysis slots (see backend/analysis_slots.py)."""
    if source is not None:

        outcome = await run_in_threadpool(_analyze_source, source, known, studied, diagnostics, hours)

        return _with_request_warnings(finish(outcome), plan_text)

    # The analysis is blocking and CPU-bound: run on a worker thread so one
    # upload never stalls every other request the server is handling.
    outcome = await run_in_threadpool(
        _analyze_upload,
        paper,
        known,
        studied,
        diagnostics,
        hours,
    )

    if outcome["status"] != SUCCESS:

        return JSONResponse(
            status_code=HTTP_STATUS[outcome["status"]],
            content=outcome,
        )

    return _with_request_warnings(finish(outcome), plan_text)


def _limit_misconfiguration():
    """A warning when PREREQAI_MAX_ANALYSIS_SECONDS is set to something unusable (so no time limit is applied); None when it is
    unset, blank or valid. Silently running unprotected would hide a typo from whoever configured the limit."""
    value = os.environ.get("PREREQAI_MAX_ANALYSIS_SECONDS", "")
    if value.strip() and _server_limits() is None:
        return (f"PREREQAI_MAX_ANALYSIS_SECONDS={value.strip()!r} is not a positive number of seconds, "
                "so no time limit was applied to this analysis.")
    return None


def _with_request_warnings(outcome, plan_text):
    """Warnings about the request itself, added to a successful analysis: a resumed plan saved for another paper (applied
    anyway) and an unusable server time limit. Failures pass through untouched."""
    if isinstance(outcome, dict) and outcome.get("status") == SUCCESS:
        from backend.session import session_manager

        extra = []
        if plan_text:
            extra.append(resume_mismatch_warning(plan_text, outcome["report"]["paper"]["title"]))
        extra.append(_limit_misconfiguration())
        extra.append(session_manager.max_age_misconfiguration())
        extra = [warning for warning in extra if warning]
        if extra:
            outcome["warnings"] = [*(outcome.get("warnings") or []), *extra]
    return outcome


def _unsaved(response: dict) -> dict:
    """The change was applied in memory; when it could not be written to PREREQAI_SESSION_DIR, say so (as analysis does)
    instead of letting the learner believe their progress will survive a server restart."""
    from backend.session import session_manager

    if not session_manager.last_save_ok:
        response["warnings"] = [
            "This change could not be saved to PREREQAI_SESSION_DIR, so it will not survive a server restart; "
            "check that the directory exists and is writable."
        ]
    return response


def _update_studied(session_id: str, concept: str, studied: bool):

    action = platform.mark_concept_studied if studied else platform.unmark_concept_studied

    try:

        progress = action(session_id, concept)

    except ValueError as error:

        return failure_response(
            422,
            "study_progress",
            str(error),
            hint="Use a concept name from the session's study plan (GET /api/session/{session_id} lists study_progress).",
        )

    if progress is None:

        return session_not_found(session_id)

    return _unsaved({"status": "success", "session_id": session_id, **progress})


@router.post("/sessions/{session_id}/studied")
async def mark_concept_studied(

    session_id: str,
    concept: str,
):
    """Mark a concept from the session's study plan as studied; returns the updated readiness."""

    return _update_studied(session_id, concept, True)


@router.delete("/sessions/{session_id}/studied")
async def unmark_concept_studied(

    session_id: str,
    concept: str,
):
    """Undo a mistaken mark: the concept goes back to not studied and readiness drops accordingly."""

    return _update_studied(session_id, concept, False)


@router.post("/sessions/{session_id}/known")
async def mark_concept_known(

    session_id: str,
    concept: str,
):
    """Drop a concept the learner already knows from the session's study plan; the plan, time estimate and readiness are rebuilt."""

    try:

        report = platform.mark_concept_known(session_id, concept)

    except ValueError as error:

        return failure_response(
            422,
            "study_progress",
            str(error),
            hint="Use a concept name from the session's study plan (GET /api/session/{session_id}).",
        )

    if report is None:

        return session_not_found(session_id)

    # Same fields as the /studied endpoints answer with, plus the rebuilt report (the plan itself changed).
    return _unsaved({
        "status": "success",
        "session_id": session_id,
        "study_progress": report["study_progress"],
        "readiness": report["readiness"],
        "study_time": report["study_time"],
        "report": report,
    })


@router.delete("/sessions/{session_id}/known")
async def unmark_concept_known(

    session_id: str,
    concept: str,
):
    """Undo a mistaken "known": the concept returns to the study plan; the plan, time estimate and readiness are rebuilt."""

    try:

        report = platform.unmark_concept_known(session_id, concept)

    except ValueError as error:

        return failure_response(
            422,
            "study_progress",
            str(error),
            hint="Use a concept you marked known in this session (POST /api/prerequisites/sessions/{session_id}/known).",
        )

    if report is None:

        return session_not_found(session_id)

    return _unsaved({
        "status": "success",
        "session_id": session_id,
        "study_progress": report["study_progress"],
        "readiness": report["readiness"],
        "study_time": report["study_time"],
        "report": report,
    })
