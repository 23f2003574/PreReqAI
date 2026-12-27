from typing import Any
import difflib
import logging
import os
import re
from copy import deepcopy
from time import perf_counter

import pymupdf
import requests
import urllib3

from backend.ingestion.arxiv_resolver import RETRY_COUNTER
from backend.ingestion.pdf_url_resolver import PdfUrlError
from backend.parsing.scientific_section_parser import absorbed_heading_candidates
from backend.analysis_cache import analysis_cache, file_key
from backend.observability import log_event
from backend.pipeline.research_paper_pipeline import PipelineResult
from backend.prerequisites.study_time_estimator import parse_hours_per_day

from backend.api.workflow_result import (
    REQUIRED_REPORT_KEYS,
    cancelled_body,
    failure_body,
    limit_exceeded_body,
    success_body,
    terminal_violations,
    timeout_body,
)
from backend.engine import (
    InteractiveResearchEngine,
)
from backend.llm.config import (
    InvalidConfigurationError,
)
from backend.pipeline import (
    InteractiveLearningPipeline,
    ResearchNavigationPipeline,
    ResearchPaperPipeline,
)
from backend.pipeline.research_paper_pipeline import (
    PIPELINE_STAGES,
    PaperTooLarge,
    PipelineCancelled,
)


def _diagnostics(outcome: dict, stage_timings: dict, report, failed_stage=None, download_retries=0) -> dict:
    """What the run already knows, for development: final status, completed
    stages with their durations, where a failed run stopped, warnings and the
    report's own statistics. Counts and timings only -- no inputs or paths.
    completed_stages holds only stages that finished: the stage that failed
    (failed_stage) and every stage after it are never listed."""
    completed = list(stage_timings)
    return {
        "status": outcome["status"], "stage": outcome["stage"], "completed_stages": completed,
        "failed_after": completed[-1] if outcome["status"] == "failure" and completed else None,
        "failed_stage": failed_stage if outcome["status"] == "failure" else None,
        "stopped_after": completed[-1] if outcome["status"] in ("cancelled", "limit_exceeded", "timeout") and completed else None,
        "stage_seconds": dict(stage_timings), "total_seconds": round(sum(stage_timings.values()), 6),
        "slowest_stage": max(stage_timings, key=lambda name: stage_timings[name]) if stage_timings else None,
        "download_retries": download_retries,  # transient arXiv/DOI download failures that were retried in this run
        "warnings": list(outcome["warnings"]), "statistics": dict(report["statistics"]) if report else None,
    }


# PyMuPDF reports a missing file with its own FileNotFoundError (a RuntimeError).
_log = logging.getLogger("prereqai.analysis")
_log.addHandler(logging.NullHandler())  # library default: silent (the CLI reports failures itself); backend.main turns the server log on

_MISSING_FILE_ERRORS = (FileNotFoundError, getattr(pymupdf, "FileNotFoundError", FileNotFoundError))


def _absorbed_heading_warning(paper) -> list:
    """Possible headings the section parser did not recognise: their text is filed under the previous section."""
    try:
        found = absorbed_heading_candidates(paper)
    except Exception:  # a diagnostic must never fail an analysis
        return []
    if not found:
        return []
    shown = "; ".join(f"{line!r} (inside '{title}')" for title, line in found[:5])
    more = f" and {len(found) - 5} more" if len(found) > 5 else ""
    return [
        f"Possible section headings were not recognised and may be filed under the previous section: {shown}{more}. "
        "Concepts are still detected, but section-based reasoning for this text may be imprecise."
    ]


def _repair_warning(file_path) -> list:
    """A PDF cut short (an interrupted download or copy) is opened by MuPDF after repair and reads as a shorter paper, so the plan
    would silently miss its later sections: say so, so the learner re-fetches the file instead of trusting a partial analysis."""
    try:
        from backend.ingestion import isolated_parse

        repaired = isolated_parse.was_repaired(file_path) if isolated_parse.enabled() else None  # the worker already saw the file: the server does not open it
        if repaired is None:
            import pymupdf

            with pymupdf.open(file_path) as pdf:
                repaired = pdf.is_repaired
    except Exception:  # the analysis already read the file; a second open failing must not turn it into a failure
        return []
    return [
        "The PDF was damaged (it may be cut short, e.g. an interrupted download) and could only be partly read, so concepts from "
        "the missing pages are not in this analysis; download the paper again and re-run."
    ] if repaired else []


# The share of the analysis time limit OCR may use, so the stages after ingestion still fit in the limit and a partial result can be returned.
OCR_TIME_SHARE = 0.5


def _unreadable_hint(pages) -> str:
    """Why a PDF with no readable text could not be read, in the learner's terms: OCR stopped at its time limit, OCR could not run (no engine or language data on this server; the reason is the engine's own), or
    the file has no text layer and no scanned page was recognised. A scan is never reported as merely 'image-only' when the server could have read it with OCR (20 Dec 2026)."""
    if any(getattr(page, "ocr_stopped", False) for page in pages):
        return "OCR stopped at the time limit before any page was read: raise the time limit or analyse a smaller scan."
    reasons = list(dict.fromkeys(str(getattr(page, "ocr_error", "") or "") for page in pages if getattr(page, "ocr_error", "")))
    if reasons:
        return (f"The PDF is scanned or image-only, and this server could not run OCR on it ({'; '.join(reasons)[:300]}). Ask the operator to install Tesseract with its language data "
                "(see PREREQAI_OCR_LANGS), or upload a text-based PDF.")
    return "The PDF looks scanned, image-only or font-encoded without a text layer. Upload a text-based PDF, or run OCR on it first and upload the result."


def _has_readable_text(paper) -> bool:
    """Whether at least one page holds readable text (letters left after the font-encoding placeholders such as (cid:12) are removed)."""
    for page in paper.pages or []:
        text = _UNREADABLE.sub("", getattr(page, "text", "") or "")
        if text.strip() and any(c.isalpha() for c in text):
            return True
    return False


def _page_list(numbers) -> str:
    return ", ".join(str(n) for n in numbers)


def _confidence_warning(paper) -> list:
    """A low extraction confidence (see backend/extraction_confidence.py) as run warnings; nothing for a paper that extracted normally."""
    from backend.extraction_confidence import assess, warning_lines

    return warning_lines(assess(paper))


def _ocr_warning(paper) -> list:
    """Pages whose text came from OCR (recognition errors are possible) and scanned pages that could not be read at all."""
    pages = paper.pages or []
    used = [p.page_number for p in pages if getattr(p, "ocr", False) and not getattr(p, "ocr_regions", 0)]
    partly = [p.page_number for p in pages if getattr(p, "ocr", False) and getattr(p, "ocr_regions", 0)]
    stopped = [p for p in pages if getattr(p, "ocr_stopped", False)]
    failed = [(p.page_number, p.ocr_error) for p in pages if getattr(p, "ocr_error", "") and not getattr(p, "ocr_stopped", False)]
    notes = []
    if stopped:
        notes.append(f"This analysis is partial: OCR stopped because {stopped[0].ocr_error}, so scanned pages {_page_list(p.page_number for p in stopped)} were not "
                     "recognised and are missing; the pages read before the limit are included. Raise the time limit (or analyse a smaller scan) for the whole paper.")
    if used:
        notes.append(f"Pages {_page_list(used)} are scans; their text was recognised by OCR, so words may be misread and some concepts missed or wrongly detected.")
    if partly:
        notes.append(f"Pages {_page_list(partly)} have a readable text layer and an image with text; only the image's text was recognised by OCR, so words from the image may be misread.")
    turned = [(p.page_number, p.ocr_rotation) for p in pages if getattr(p, "ocr_rotation", 0) and not getattr(p, "ocr_regions", 0)]
    if turned:
        notes.append("Scanned pages " + _page_list(f"{n} (turned {d} degrees)" for n, d in turned) + " were upside down or sideways; they were rotated before recognition.")
    for page in pages:
        if getattr(page, "ocr_warning", ""):
            notes.append(f"Page {page.page_number}: {page.ocr_warning}.")
    if failed:
        reasons = sorted({reason for _, reason in failed})
        notes.append(f"Scanned pages {_page_list(n for n, _ in failed)} could not be read and are missing from this analysis ({'; '.join(reasons)}).")
    return notes


def _running_text_warning(paper) -> list:
    """Repeated header, footer and page-number lines that were removed before analysis (so they were not counted as mentions)."""
    removed = sum(getattr(page, "removed_lines", 0) for page in (paper.pages or []))
    return [f"Removed {removed} repeated header, footer or page-number line{'s' if removed != 1 else ''} (lines that open or close many pages) "
            "before analysis, so they were not counted as mentions of concepts."] if removed else []


def _caused_by(exc: BaseException | None, types) -> bool:
    """Whether `exc` is, or was caused by, an exception of `types`. A stage may
    wrap an error in its own ("raise ... from", or as its first argument)."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, types):
            return True
        wrapped = exc.args[0] if exc.args and isinstance(exc.args[0], BaseException) else None
        exc = exc.__cause__ or wrapped
    return False


def _is_timeout(exc: BaseException) -> bool:
    """Whether `exc` is, or was caused by, an operation running out of time.
    requests reports a read timeout while downloading the body as a plain
    ConnectionError wrapping urllib3's ReadTimeoutError, and a stage may wrap a
    timeout in its own error ("raise ... from"); both are still timeouts."""
    return _caused_by(exc, (requests.exceptions.Timeout, TimeoutError, urllib3.exceptions.TimeoutError))


# Stages that read the user's input: a failure there is about the paper or its path, which the
# generic hints already explain. A failure in any later stage is an internal one.
_INPUT_STAGES = ("source_detector", "source_resolver", "ingestion")


def _stopped_outcome(exc: Exception, exceeded_limits=None) -> dict:
    """The terminal outcome of an analysis run that raised `exc`: a cancellation
    caused by an exceeded time limit (exceeded_limits) is limit_exceeded, any
    other cancellation is cancelled, a timed-out operation (in practice the
    arXiv/Crossref download) is timeout, and anything else is a failure."""
    if isinstance(exc, PipelineCancelled):
        if exceeded_limits is not None:
            return limit_exceeded_body(
                "analysis", f"The analysis exceeded its time limit of {exceeded_limits.max_seconds} seconds.",
                hint="Raise the time limit or analyse a smaller paper; nothing was kept.",
            )
        return cancelled_body(
            "analysis", "Analysis was cancelled before it finished.",
            hint="Run the analysis again to start over; nothing was kept.",
        )
    if isinstance(exc, PdfUrlError):  # a direct PDF link that could not be used: say why and what to do
        if exc.kind == "too_large":
            return limit_exceeded_body("analysis", str(exc), hint=exc.hint)
        if exc.kind == "timeout":
            return timeout_body("analysis", str(exc), error=exc, hint=exc.hint)
        return failure_body("analysis", str(exc), error=exc, hint=exc.hint)
    if isinstance(exc, PaperTooLarge):
        return limit_exceeded_body("analysis", str(exc), hint="Raise the file size limit or analyse a smaller paper.")
    if _is_timeout(exc):
        return timeout_body(
            "analysis", f"The analysis timed out: {exc}", error=exc,
            hint="Check the network connection and try again; nothing was kept.",
        )
    if _caused_by(exc, _MISSING_FILE_ERRORS):  # a mistyped path is not a bad paper
        return failure_body(
            "analysis", f"Failed to process the uploaded paper: {exc}", error=exc,
            hint="Check the paper path: it must name an existing PDF file (relative paths start from the current directory).",
        )
    if _caused_by(exc, (requests.exceptions.RequestException,)):  # the arXiv/DOI download failed; the paper was never read
        detail, hint = _download_failure(exc)
        return failure_body("analysis", detail, error=exc, hint=hint)
    if isinstance(exc, ValueError) and str(exc).startswith("Unsupported research source"):  # e.g. a .txt file or a directory
        if re.match(r"(arxiv|doi)\s*:|\S*(arxiv|doi)\.org|10\.\d{4,}|[a-z][a-z0-9+.\-]*://", str(exc).partition(": ")[2].strip(), re.IGNORECASE):  # an attempted link: say what a valid one looks like
            return failure_body(
                "analysis", f"Failed to process the uploaded paper: {exc}", error=exc,
                hint="That does not look like a valid arXiv or DOI reference. Give it alone, as https://arxiv.org/abs/1706.03762 or "
                     "arXiv:1706.03762 (YYMM.NNNNN, optionally v2), or as a DOI such as 10.1000/xyz123 or https://doi.org/10.1000/xyz123. "
                     "Only arXiv links and DOIs are downloaded: for any other site, download the PDF and pass its path.",
            )
        return failure_body(
            "analysis", f"Failed to process the uploaded paper: {exc}", error=exc,
            hint="The paper must be a PDF file (a path ending in .pdf), not another file type or a directory.",
        )
    if "encrypted" in str(exc).casefold():  # a password-protected PDF: say so instead of a bare library message
        return failure_body(
            "analysis", "The paper is a password-protected PDF and cannot be read.", error=exc,
            hint="Remove the password (for example, print the PDF to a new file) and upload that copy.",
        )
    hint = ("The file is empty (0 bytes), perhaps from an interrupted download or save: upload a PDF that has content."
            if type(exc).__name__ == "EmptyFileError" else
            "Upload a text-based PDF research paper.")  # `detail` keeps its wording: clients read it
    return failure_body(
        "analysis", f"Failed to process the uploaded paper: {exc}", error=exc,
        hint=hint,
    )


def _download_failure(exc: BaseException | None) -> tuple:
    """(detail, hint) for a failed arXiv/DOI download: what the server said, or that it could not be reached, instead of the
    HTTP library's connection-pool dump (still available in the failure's `error`)."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        response = getattr(exc, "response", None)
        status = getattr(response, "status_code", None)
        if isinstance(exc, requests.exceptions.HTTPError) and status:
            if status in (404, 410):
                return (f"No paper was found at that arXiv link or DOI (the server answered HTTP {status}).",
                        "Check the arXiv ID or DOI for typos, or download the PDF and pass its path.")
            return (f"The server refused to provide the paper (HTTP {status}).",
                    "Try again in a few minutes, or download the PDF and pass its path.")
        wrapped = exc.args[0] if exc.args and isinstance(exc.args[0], BaseException) else None
        exc = exc.__cause__ or wrapped
    return ("Could not download the paper: the arXiv or DOI server could not be reached.",
            "The paper could not be downloaded: check the network connection and the arXiv or DOI link, or download the PDF and pass its path.")


def _concept_label(name: str) -> str:
    """A learner-typed concept name with stray and repeated whitespace collapsed ("  linear   algebra " -> "linear algebra")."""
    return " ".join(name.split())


def _split_names(values) -> list:
    """`known`/`studied` values with comma-separated lists split, so every surface (CLI, upload form, Python)
    accepts "Probability,Calculus"; concept names never contain commas."""
    return [name for value in (values or ()) for name in str(value).split(",")]


def _concept_key(name: str) -> str:
    """How concept names are compared everywhere (--known/--studied, the session endpoints): case, whitespace, hyphens
    and underscores are ignored, as the tutor already does for names in questions ("linear-algebra" is "Linear Algebra")."""
    return re.sub(r"[\s\-_]+", " ", name).strip().casefold()


def _did_you_mean(name, concept_names):
    """' (did you mean 'Probability'?)' for a near-miss spelling of a prerequisite, else nothing."""
    by_folded = {_concept_key(concept): concept for concept in concept_names}
    folded = _concept_key(str(name))
    if folded in by_folded:  # spelled right: it is simply not in the plan (e.g. already known)
        return ""
    close = difflib.get_close_matches(folded, by_folded, n=1, cutoff=0.7)
    if not close and len(folded) >= 3:  # shorthand such as "Linear" or "Neural": a word or the start of exactly one concept
        close = [key for key in by_folded if key.startswith(folded) or folded in key.split()]
        close = close if len(close) == 1 else []
    return f" (did you mean {by_folded[close[0]]!r}?)" if close else ""


# Why a prerequisite the learner marked known counts as satisfied.
KNOWN_REASON = "Already known (reported by the learner)"

# The report sections that change when the learner studies a concept.
PROGRESS_REPORT_KEYS = ("study_progress", "readiness", "study_actions", "prerequisite_tree", "study_time")


_UNREADABLE = re.compile(r"\(cid:\d+\)|\ufffd")


def _outcome_category(outcome):
    """The observability error category (backend/observability.py) of a non-successful analysis outcome, from its status, error type and the fixed wording of its message."""
    from backend.observability import ERROR_CATEGORIES

    status, detail, kind = outcome.get("status"), str(outcome.get("detail", "")).lower(), str((outcome.get("error") or {}).get("type", ""))
    if status == "cancelled":
        return "cancelled"
    if getattr(outcome, "category", None) in ERROR_CATEGORIES:  # carried from the exception or guard outcome: no guessing from wording
        return outcome.category
    if "took longer" in detail or "time limit" in detail or "max_seconds" in detail:  # outcomes that carry no category (older bodies)
        return "timeout"
    if "memory" in detail or ("larger than the limit" in detail and kind == "PdfGuardError"):
        return "resource_limit"
    if "worker" in detail or "damaged" in detail:
        return "worker_failure"
    if status == "limit_exceeded" or "too many pages" in detail or "page is too large" in detail:
        return "input_limit"
    if kind in ("ValueError", "TypeError", "KeyError"):
        return "invalid_input"
    return "internal"


class PreReqAIPlatform:
    """
    High-level platform entry point
    coordinating every educational
    subsystem: analysis (PDF to
    knowledge graph and prerequisites),
    navigation, interaction, and the
    learning workflow/tutoring pipeline.
    """

    def __init__(self):

        self.analysis = (
            ResearchPaperPipeline()
        )

        self.navigation = (
            ResearchNavigationPipeline()
        )

        self.interaction = (
            InteractiveResearchEngine()
        )

        self.learning = (
            InteractiveLearningPipeline()
        )

    def analyze(self, file_path: str, diagnostics: bool = False, should_cancel=None, limits=None, known=(), studied=(), labels=("--known", "--studied"), hours_per_day=None) -> dict:
        """The workflow's public entry point: _analyze() plus the final-state guard. A result that is
        not a valid terminal state (see workflow_result.terminal_violations) is never returned as it
        is -- it becomes a failure at stage "finalization"."""
        started = perf_counter()
        hours_per_day = parse_hours_per_day(hours_per_day) if hours_per_day is not None else None  # ValueError: the caller names the input
        outcome = self._analyze(file_path, diagnostics, should_cancel, limits, _split_names(known), _split_names(studied), labels, hours_per_day)
        self._log_unsuccessful(outcome, perf_counter() - started)
        error_type = (outcome.get("error") or {}).get("type")
        log_event("analysis", level=20 if outcome.get("status") == "success" else 30, status=outcome.get("status"), stage=outcome.get("stage"), duration_ms=(perf_counter() - started) * 1000,
                  error_type=error_type, error_category=None if outcome.get("status") == "success" else _outcome_category(outcome))
        problems = terminal_violations(outcome)
        if problems:
            outcome = failure_body(
                "finalization", "The analysis did not reach a valid final state: " + "; ".join(problems),
                error=RuntimeError("; ".join(problems)), hint="This is a bug in the workflow; report it.",
            )
            if diagnostics:
                outcome["diagnostics"] = _diagnostics(outcome, {}, None)
        return outcome

    @staticmethod
    def _log_unsuccessful(outcome: dict, elapsed: float) -> None:
        """One server-side log line for an analysis that did not succeed, so an operator can tell which stage failed and why
        without the client's response. Only the status, the failing stage, the error type and the elapsed time are logged: never
        the message or paper text (which can echo the input), the file path or the learner's concept names."""
        if outcome.get("status") == "success":
            return
        stage_note = re.search(r"in analysis stage '([a-z_]+)'", str(outcome.get("detail", "")))
        failed_stage = (outcome.get("diagnostics") or {}).get("failed_stage") or (stage_note.group(1) if stage_note else None)
        _log.warning(
            "analysis %s: stage=%s failed_stage=%s error=%s elapsed=%.3fs",
            outcome.get("status"), outcome.get("stage"), failed_stage, (outcome.get("error") or {}).get("type"), elapsed,
        )

    def _analyze(self, file_path: str, diagnostics: bool, should_cancel, limits, known=(), studied=(), labels=("--known", "--studied"), hours_per_day=None) -> dict:
        """Run the analysis pipeline on a paper PDF and open a learning
        session for it. Returns the public workflow result envelope
        (backend.api.workflow_result): a success body carrying session_id and
        report, or a failure body for the analysis stage. This is the one
        place the analysis workflow is turned into a public result; the HTTP
        endpoint and the CLI both call it. With diagnostics=True the result
        also carries a "diagnostics" summary (see _diagnostics); otherwise the
        result is exactly as before. should_cancel is an optional callable polled
        between stages; when it returns True the run stops before the next
        stage and the result has status "cancelled" (no session is created).
        limits is an optional AnalysisLimits: an invalid one is a failure at
        stage "configuration"; a run that hits one ends with status
        "limit_exceeded" (distinct from failure and cancellation, and with no
        session). The default is no limits."""
        from backend.session import session_manager

        retries: dict[str, Any] = {}  # filled by the download retry loop during this run (see RETRY_COUNTER)

        def with_diagnostics(outcome, timings=None, report=None, failed_stage=None):
            if diagnostics:
                outcome["diagnostics"] = _diagnostics(outcome, timings or {}, report, failed_stage, retries.get("download_retries", 0))
            return outcome

        exceeded = []
        if limits is not None:
            try:
                limits.validate()
            except InvalidConfigurationError as exc:
                return with_diagnostics(failure_body(
                    "configuration", f"Invalid analysis limits: {exc}", error=exc,
                    hint="Limits must be positive numbers; leave them unset for no limit.",
                ))
            if limits.max_file_bytes is not None and os.path.isfile(file_path) and os.path.getsize(file_path) > limits.max_file_bytes:
                return with_diagnostics(limit_exceeded_body(
                    "analysis", f"The paper is larger than the limit of {limits.max_file_bytes} bytes.",
                    hint="Raise the file size limit or analyse a smaller paper.",
                ))
            if limits.max_seconds is not None:
                deadline = perf_counter() + limits.max_seconds
                user_cancel = should_cancel

                def should_cancel():
                    if user_cancel is not None and user_cancel():
                        return True
                    if perf_counter() > deadline:
                        exceeded.append("max_seconds")
                        return True
                    return False

        counter_token = RETRY_COUNTER.set(retries)
        try:
            def produce():  # the pipeline itself; a run whose OCR budget left scanned pages unread is partial and is never cached
                run = self.analysis.run(file_path, should_cancel=should_cancel,
                                        **({'max_file_bytes': limits.max_file_bytes} if limits is not None and limits.max_file_bytes is not None else {}),
                                        **({'ocr_seconds': limits.max_seconds * OCR_TIME_SHARE} if limits is not None and limits.max_seconds is not None else {}))
                for stage, seconds in run.timings.items():  # one event per analysis stage with its duration (a cache hit runs no stage)
                    if isinstance(seconds, (int, float)):
                        log_event("stage", stage=stage, duration_ms=seconds * 1000)
                return {"paper": run.paper, "report": run.report, "timings": run.timings,
                        "partial": any(getattr(page, "ocr_stopped", False) for page in (run.paper.pages or []))}

            # The same file (by its SHA-256) analysed again under the same pipeline version is not analysed again: see backend/analysis_cache.py
            entry, hit = analysis_cache.fetch(file_key(file_path), produce, should_cancel)
            result = PipelineResult(paper=entry["paper"], report=entry["report"], timings=entry["timings"])
            if hit:
                result.paper.source_path = file_path  # the copy belongs to this request's file, not to the upload that filled the cache
        except Exception as exc:
            # Every way a run can stop becomes one terminal outcome here, with what finished before it.
            outcome = _stopped_outcome(exc, limits if exceeded else None)
            failed_stage = getattr(exc, "failed_stage", None) if outcome["status"] == "failure" else None
            if failed_stage not in (None, *_INPUT_STAGES):  # name the stage so the failure can be located without --diagnose
                outcome["detail"] += f" (in analysis stage '{failed_stage}')"
                outcome["hint"] = (f"The '{failed_stage}' stage failed on this paper, which usually means a bug rather than a "
                                   f"problem with the file; re-run with --diagnose and report it.")
            return with_diagnostics(outcome, getattr(exc, "stage_timings", {}), failed_stage=failed_stage)
        finally:
            RETRY_COUNTER.reset(counter_token)
        incomplete = [stage for stage in PIPELINE_STAGES if stage not in result.timings]
        incomplete += [f"report.{key}" for key in REQUIRED_REPORT_KEYS if key not in result.report]
        if incomplete:  # a partial result must never open a session or be reported as a success
            return with_diagnostics(failure_body(
                "finalization", f"The analysis did not complete: {', '.join(incomplete)}",
                error=RuntimeError("incomplete analysis"), hint="This is a bug in the workflow; report it.",
            ), result.timings)
        if hours_per_day is not None:  # the learner's daily study time: rebuild the estimate and its schedule (also used by every later rebuild)
            result.paper.hours_per_day = hours_per_day
            self.analysis.study_time_estimator.estimate(result.paper)
            result.report["study_time"] = self.analysis.report_generator.generate(result.paper)["study_time"]
        known_label, studied_label = labels  # how the caller names these inputs: CLI flags by default, form fields over HTTP
        concept_names = [item["concept"] for item in result.report.get("missing_prerequisites", [])]
        in_plan = {_concept_key(step.concept) for step in result.paper.learning_plan}
        not_studied: list[Any] = []
        if known:  # the studied concepts are completed inside the one rebuild, not in a second pass
            unmatched = self._personalize(result, known, studied, not_studied)
        else:
            unmatched = []
            not_studied = self._apply_studied(result, studied) if studied else []
        # a name that was in the plan but dropped by --known is not "missing from the plan": say what happened
        also_known = [name for name in not_studied if _concept_key(name) in in_plan]
        not_studied = [name for name in not_studied if name not in also_known]
        if not _has_readable_text(result.paper):  # nothing to analyse: a failure with a hint, never a session whose empty plan reads as a finished analysis
            return with_diagnostics(failure_body(
                "analysis", "No readable text could be extracted from this PDF, so there is nothing to analyse.",
                error=ValueError("no readable text on any page"),
                hint=_unreadable_hint(result.paper.pages or []),
            ), result.timings)
        # The session keeps its own copy of the report: the caller owns the one returned below, and
        # changing it must not change what later session requests (tutoring, lookups) read.
        session = session_manager.create(
            paper_title=result.report["paper"]["title"], report=deepcopy(result.report), paper=result.paper,
        )
        unsaved = [] if session_manager.last_save_ok else [
            "The session could not be saved to PREREQAI_SESSION_DIR, so it will not survive a server restart; "
            "check that the directory exists and is writable."
        ]
        no_concepts = []
        if not result.report.get("concepts"):
            page_texts = [(getattr(page, "text", "") or "") for page in (result.paper.pages or [])]
            has_text = any(text.strip() for text in page_texts)
            # Font-encoding failures extract as "(cid:12)" placeholders or U+FFFD: that is text, but not readable text.
            readable = any(_UNREADABLE.sub("", text).strip() and any(c.isalpha() for c in _UNREADABLE.sub("", text)) for text in page_texts)
            from backend import language

            foreign = language.detect(" ".join(page_texts))["language"] == "not_english"
            no_concepts = [
                "No concepts were detected in this paper, so the study plan is empty and its readiness is not assessed."
                + (" The text does not look like English, and PreReqAI analyses English papers." if foreign else "")
                + ("" if has_text and readable else
                   " The PDF text is unreadable (font-encoding placeholders such as (cid:12)); run OCR on it first." if has_text else
                   " The PDF has no extractable text (a scanned or image-only paper?); run OCR on it first.")
            ]
        outcome = success_body(
            "Prerequisite Explorer", "session_created", session_id=session.session_id, report=result.report,
            timings=result.timings,
            warnings=unsaved + _repair_warning(file_path) + _absorbed_heading_warning(result.paper) + _ocr_warning(result.paper) + _confidence_warning(result.paper) + _running_text_warning(result.paper) + no_concepts + [f"{known_label} {name!r} is not in this paper's study plan and was ignored{_did_you_mean(name, concept_names)}" for name in unmatched]
            + [f"{studied_label} {name!r} was ignored because you also said you already know it, so it is not in the study plan" for name in also_known]
            + [f"{studied_label} {name!r} is not in this paper's study plan and was ignored{_did_you_mean(name, concept_names)}" for name in not_studied],
        )
        return with_diagnostics(outcome, result.timings, result.report)

    def mark_concept_studied(self, session_id: str, concept: str) -> dict | None:
        """Record that the learner finished studying `concept` in an analysed session and return the
        refreshed study progress and readiness. None: unknown session; ValueError: concept not in its plan.
        The concept name is matched ignoring case and surrounding spaces."""
        return self._set_concept_studied(session_id, concept, True)

    def unmark_concept_studied(self, session_id: str, concept: str) -> dict | None:
        """Undo a mistaken `mark_concept_studied`; same return values and errors."""
        return self._set_concept_studied(session_id, concept, False)

    def _set_concept_studied(self, session_id: str, concept: str, studied: bool) -> dict | None:
        from backend.progress import StudyProgressTracker
        from backend.session import session_manager

        session = session_manager.get(session_id)
        if session is None or session.paper is None:
            return None
        from backend import adaptive_plan
        from backend.models.paper import StudyProgress

        planned = {_concept_key(item.concept): item.concept for item in session.paper.study_progress}
        again = {_concept_key(step["concept"]): step["concept"] for step in adaptive_plan.session_report(session).get("learning_plan", []) if step.get("reinstated")}
        own = {_concept_key(step.concept) for step in session.paper.learning_plan}
        own |= {_concept_key(item.concept) for item in session.paper.study_progress if item.concept.startswith("Math: ")}  # a mathematics step stays a progress item when unmarked
        planned.update({key: name for key, name in again.items() if key not in planned})  # a known subject that assessed answers planned again is a step of the plan too (24 Dec 2026)
        from backend import math_plan

        planned.update({_concept_key(step["concept"]): step["concept"] for step in math_plan.paper_steps(session.paper)
                        if _concept_key(step["concept"]) not in planned})  # the paper's mathematics steps, which the plan schedules and readiness waits for (25 Dec 2026)
        if _concept_key(concept) not in planned:  # matched like --studied and question topics: case-insensitively
            raise ValueError(f"'{concept}' is not a concept in this session's study plan ({', '.join(planned.values()) or 'it is empty'})")
        concept = planned[_concept_key(concept)]
        if _concept_key(concept) not in own:  # a step planned again, outside the analysis's own plan: its studied mark is a progress item of its own
            session.paper.study_progress = [item for item in session.paper.study_progress if _concept_key(item.concept) != _concept_key(concept)]
            if studied:  # unmarking removes the item, so the adapted plan schedules the step again rather than a stale unstudied item blocking readiness
                session.paper.study_progress.append(StudyProgress(concept=concept, completed=True, progress_percent=100))
        tracker = StudyProgressTracker()
        (tracker.complete if studied else tracker.reset)(session.paper, concept)
        self._refresh_progress(session.paper, session.report)
        session_manager.save(session)
        # the adapted view, as GET /api/session/{id} gives it (26 Dec 2026): the page shows this response, so a step the assessed answers planned again keeps the paper from reading as ready
        adapted = adaptive_plan.session_report(session)
        return {"study_progress": adapted.get("study_progress", []), "readiness": adapted.get("readiness"), "study_time": adapted.get("study_time")}

    def _refresh_progress(self, paper, report) -> dict:
        """Re-evaluate readiness after the paper's study progress changed and copy the parts of a freshly
        generated report that depend on it into `report`; returns the fresh report. The one place that
        knows which report keys follow progress (analysis-time --studied and the session endpoints share it)."""
        self.analysis.readiness_engine.evaluate(paper)
        self.analysis.study_time_estimator.estimate(paper)  # the schedule covers what is still unstudied
        fresh = self.analysis.report_generator.generate(paper)
        for key in PROGRESS_REPORT_KEYS:
            report[key] = fresh[key]
        return fresh

    def mark_concept_known(self, session_id: str, concept: str) -> dict | None:
        """Drop a concept the learner already knows from an analysed session's study plan (like --known at
        analysis time) and return the rebuilt report. None: unknown session; ValueError: concept not in its plan."""
        from types import SimpleNamespace
        from backend.session import session_manager

        session = session_manager.get(session_id)
        if session is None or session.paper is None:
            return None
        planned = {_concept_key(item.concept): item.concept for item in session.paper.learning_plan}
        if _concept_key(concept) not in planned and any(
            _concept_key(item.concept) == _concept_key(concept) and item.reason == KNOWN_REASON
            for item in session.paper.missing_prerequisites
        ):  # already marked known: repeating the request (a retry, a double click) changes nothing
            return session.report
        if _concept_key(concept) not in planned:
            raise ValueError(f"'{concept}' is not a concept in this session's study plan ({', '.join(planned.values()) or 'it is empty'})")
        target = SimpleNamespace(paper=session.paper, report=session.report)
        studied = [item.concept for item in session.paper.study_progress if item.completed]  # rebuilding the plan resets progress
        name = planned[_concept_key(concept)]
        backup = (deepcopy(session.paper), deepcopy(session.report))  # before the note below, so a failed rebuild leaves no trace of it
        try:
            if name in studied:  # remember it: un-marking known must not lose the study progress
                session.paper.studied_while_known = [*getattr(session.paper, "studied_while_known", []), name]
            self._personalize(target, [name], [item for item in studied if item != name])
        except BaseException:  # the rebuild changes the paper in place: a failed one must not leave a half-updated session
            session.paper, session.report = backup
            raise
        session_manager.save(session)
        return session.report

    def unmark_concept_known(self, session_id: str, concept: str) -> dict | None:
        """Undo a mistaken `mark_concept_known`: the concept returns to the study plan (with its resource and hours)
        and the rebuilt report is returned; other known concepts stay known and studied progress is kept.
        None: unknown session; ValueError: the concept is not currently marked known."""
        from types import SimpleNamespace
        from backend.session import session_manager

        session = session_manager.get(session_id)
        if session is None or session.paper is None:
            return None
        paper, pipeline = session.paper, self.analysis
        known = {_concept_key(item.concept): item.concept for item in paper.missing_prerequisites if item.reason == KNOWN_REASON}
        if _concept_key(concept) not in known:
            raise ValueError(f"'{concept}' is not marked as known in this session ({', '.join(known.values()) or 'nothing is marked known'})")
        remaining = [name for key, name in known.items() if key != _concept_key(concept)]
        studied = [item.concept for item in paper.study_progress if item.completed]
        kept = getattr(paper, "studied_while_known", [])
        studied += [name for name in kept if _concept_key(name) == _concept_key(concept)]  # studied before it was marked known
        backup = (deepcopy(paper), deepcopy(session.report))
        try:
            paper.studied_while_known = [name for name in kept if _concept_key(name) != _concept_key(concept)]
            pipeline.missing_prerequisite_analyzer.analyze(paper)  # back to the analysis-time plan, then known concepts are dropped again
            pipeline.learning_planner.generate(paper)
            pipeline.resource_recommender.recommend(paper)
            target = SimpleNamespace(paper=paper, report=session.report)
            self._personalize(target, remaining, studied)
        except BaseException:  # same as mark_concept_known: restore the session as it was before the failed rebuild
            session.paper, session.report = backup
            raise
        session_manager.save(session)
        return session.report

    def _personalize(self, result, known, studied=(), not_studied=None) -> list:
        """Drop concepts the learner says they already know from the study plan: the plan, time estimate,
        difficulty, actions, roadmap, progress and readiness are rebuilt without them, their resources are dropped and they
        are no longer reported as missing prerequisites."""
        wanted = {_concept_key(name) for name in known if name and name.strip()}
        paper, pipeline = result.paper, self.analysis
        planned = {_concept_key(step.concept) for step in paper.learning_plan}
        unmatched = sorted(_concept_label(name) for name in known if name and name.strip() and _concept_key(name) not in planned)
        paper.learning_plan = [step for step in paper.learning_plan if _concept_key(step.concept) not in wanted]
        for order, step in enumerate(paper.learning_plan, start=1):  # numbering restarts after the skipped steps
            step.order = order
        paper.learning_resources = [item for item in paper.learning_resources if _concept_key(item.concept) not in wanted]
        for prerequisite in paper.missing_prerequisites:  # a known concept is no longer missing
            if _concept_key(prerequisite.concept) in wanted and not prerequisite.satisfied:
                prerequisite.satisfied, prerequisite.reason = True, KNOWN_REASON
        pipeline.difficulty_engine.assess(paper)  # the paper is easier once known concepts are not missing
        pipeline.study_time_estimator.estimate(paper)
        pipeline.difficulty_explanation_engine.explain(paper)
        pipeline.study_action_generator.generate(paper)
        pipeline.study_roadmap_generator.generate(paper)
        pipeline.progress_tracker.initialize(paper)
        missing = self._complete_studied(paper, studied)  # before the one evaluation and report below
        if studied:
            pipeline.study_time_estimator.estimate(paper)  # the schedule leaves out what is already studied
        if not_studied is not None:
            not_studied.extend(missing)
        pipeline.readiness_engine.evaluate(paper)
        result.report.update(pipeline.report_generator.generate(paper))
        return unmatched

    def _complete_studied(self, paper, studied) -> list:
        """Mark these planned concepts completed (no readiness or report refresh); returns the names that are not in the plan."""
        planned = {_concept_key(item.concept): item.concept for item in paper.study_progress}
        names = [_concept_label(name) for name in studied if name and name.strip()]
        for name in names:
            if _concept_key(name) in planned:
                self.analysis.progress_tracker.complete(paper, planned[_concept_key(name)])
        return sorted(name for name in names if _concept_key(name) not in planned)

    def _apply_studied(self, result, studied) -> list:
        """Start the learner with these planned concepts already marked studied (progress and readiness
        follow); returns the names that are not in the study plan."""
        paper = result.paper
        missing = self._complete_studied(paper, studied)
        if len([name for name in studied if name and name.strip()]) > len(missing):  # nothing completed: the report is already current
            fresh = self._refresh_progress(paper, result.report)
            result.report["study_paths"] = fresh["study_paths"]  # analysis-time progress shapes the paths; later changes are read from GET /api/session/{id}
        return missing


# The one platform instance the HTTP application (backend.main) and its routers
# share, so the user-facing endpoints run the platform's own pipelines.
platform = PreReqAIPlatform()
