"""Asynchronous analysis jobs: submit a paper, get a job id at once, poll its status and stage, cancel it.

`POST /api/prerequisites/analyze` with the header `Prefer: respond-async` (or the form field `async=true`) takes an analysis slot (backend/analysis_slots.py: a request that finds none is refused with 503 as before), copies the upload, starts the analysis on
a thread of its own and answers 202 with a job id; the request is not held open. `GET /api/prerequisites/jobs/{id}` reports queued, running, succeeded, failed or cancelled, the pipeline stage it is in and, when it has finished, the same body the
synchronous call returns. `DELETE /api/prerequisites/jobs/{id}` asks for a cancellation, which takes effect at the next pipeline stage (a stage already running finishes first); a finished job cannot be cancelled. Whatever way a job ends (success, failure,
cancellation, an unexpected error) its slot is released and its staged upload deleted exactly once. Every job is also written to a record in a private shared folder (PREREQAI_JOBS_DIR; at most MAX_JOBS, finished ones for JOB_TTL_SECONDS), so any server worker process can report its status and cancel it, and a job whose process died or restarted is reported as failed (interrupted) instead of running for ever. (Older text: several server processes
a job is polled from the process that accepted it. The synchronous call (no Prefer header) is unchanged."""
from typing import Any
import contextvars
import json
import logging
import os
import secrets
import tempfile
import threading
import time
from pathlib import Path

from backend.filelock import alive, locked, replace_file
from backend.private_dir import private_dir

_log = logging.getLogger("prereqai.jobs")
DIR_ENV = "PREREQAI_JOBS_DIR"
PROCESS_TOKEN = secrets.token_hex(8)  # tells this run of the server from an earlier one that had the same process id (a container restarts as PID 1 every time)
STALE_SECONDS = 3 * 3600.0  # a job no process has touched for this long is not running, whatever its owner's process id says (ids are reused)

MAX_JOBS, JOB_TTL_SECONDS = 200, 3600.0
QUEUED, RUNNING, SUCCEEDED, FAILED, CANCELLED = "queued", "running", "succeeded", "failed", "cancelled"
FINISHED = (SUCCEEDED, FAILED, CANCELLED)

_current = contextvars.ContextVar("analysis_job", default=None)


class JobCancelled(BaseException):
    """Raised inside a running analysis at a stage boundary once its job was cancelled. A BaseException so no `except Exception` of the pipeline can turn it into a failure result."""


def _directory():
    configured = (os.environ.get(DIR_ENV) or "").strip()
    owner = os.getuid() if hasattr(os, "getuid") else os.environ.get("USERNAME", "user")
    return private_dir(Path(configured) if configured else Path(tempfile.gettempdir()) / f"prereqai-jobs-{owner}")


def _record_path(job_id):
    return _directory() / f"{job_id}.json"


def _read(job_id):
    """The job's record as stored, or None when there is none or it cannot be read (a torn or corrupted file is treated as absent, never raised)."""
    try:
        record = json.loads(_record_path(job_id).read_text("utf-8"))
        return record if isinstance(record, dict) and record.get("id") == job_id and record.get("status") in (QUEUED, RUNNING, *FINISHED) else None
    except (OSError, ValueError):
        return None


def _write(job, only_cancel=False):
    """Stores `job` (compare-and-set under the record's lock). A job already finished on disk is never overwritten with another outcome: the stored one wins and `job` adopts it, so two processes can never leave
    conflicting terminal states. A cancel request found on disk is adopted by `job`, and one set on `job` is stored."""
    try:
        path = _record_path(job.id)
        with locked(path, timeout=10):
            stored = _read(job.id)
            if stored is not None:
                if stored.get("cancel_requested"):
                    job.cancel_requested.set()
                if stored["status"] in FINISHED and job.status != stored["status"]:
                    job.status, job.result, job.http_status = stored["status"], stored.get("result"), stored.get("http_status")
                    job.finished.set()
                    return
            record = {"id": job.id, "status": job.status, "stage": job.stage, "stages_done": job.stages_done, "created": job.created, "updated": job.updated,
                      "cancel_requested": job.cancel_requested.is_set(), "principal": job.principal, "result": job.result, "http_status": job.http_status, "owner_pid": os.getpid(), "owner_token": PROCESS_TOKEN}
            if stored is not None and stored.get("owner_pid") != os.getpid():  # a record another process owns keeps its owner (only its cancel flag changes here)
                record.update({k: stored[k] for k in ("status", "stage", "stages_done", "updated", "result", "http_status", "owner_pid", "owner_token") if k in stored})
            temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
            temp.write_text(json.dumps(record, default=str), "utf-8")
            replace_file(temp, path)
    except OSError as error:  # the shared folder is unusable: the job still runs and is visible to this process
        _log.error("the job record cannot be stored (%s): this job is visible to this process only", error)


def _from_record(record):
    job = Job()
    job.principal = record.get("principal", "") if isinstance(record.get("principal", ""), str) else ""
    job.id, job.status, job.stage = record["id"], record["status"], record.get("stage", "")
    job.stages_done, job.created, job.updated = record.get("stages_done", 0), record.get("created", 0.0), record.get("updated", 0.0)
    job.result, job.http_status = record.get("result"), record.get("http_status")
    if record.get("cancel_requested"):
        job.cancel_requested.set()
    if job.status in FINISHED:
        job.finished.set()
    return job


def _owner_is_gone(record):
    pid = record.get("owner_pid")
    if pid == os.getpid():
        return record.get("owner_token") != PROCESS_TOKEN  # this process id, but an earlier run of the server
    return not (isinstance(pid, int) and alive(pid)) or time.time() - record.get("updated", 0) > STALE_SECONDS


def _interrupt(job_id):
    """Marks a job whose owner is gone as failed (once: the first process to look wins) and returns the record now stored."""
    with locked(_record_path(job_id), timeout=10):
        record = _read(job_id)
        if record is not None and record["status"] not in FINISHED and _owner_is_gone(record):
            record.update(status=FAILED, http_status=500, updated=time.time(), result={"status": "failed", "feature": "analysis", "stage": "analysis", "detail": "The analysis was interrupted: the server process that was running it stopped or restarted.",
                                                                                        "hint": "Submit the paper again; nothing was kept."})
            _record_path(job_id).write_text(json.dumps(record, default=str), "utf-8")
        return record


def report_stage(name):
    """Called by the pipeline before each stage: records the stage on the job this thread is running (if any) and stops the analysis when the job was cancelled."""
    job = _current.get()
    if job is not None:
        job.stage = name
        job.stages_done += 1
        job.updated = time.time()
        _write(job)  # shows the stage to every process and brings in a cancel asked of another one
        if job.cancel_requested.is_set():
            raise JobCancelled()


def cancel_requested():
    """Whether the job this thread is running was asked to cancel (False for every other caller)."""
    job = _current.get()
    if job is None:
        return False
    if not job.cancel_requested.is_set():
        stored = _read(job.id)  # a cancel asked of another process is on disk
        if stored and stored.get("cancel_requested"):
            job.cancel_requested.set()
    return job.cancel_requested.is_set()


def check_cancelled():
    """Raises JobCancelled when the job this thread is running was cancelled: called inside long loops (OCR pages, table pages) and while waiting for a worker, so a cancel does not wait for a stage to end."""
    if cancel_requested():
        raise JobCancelled()


def _principal_now():
    from backend import principal

    return principal.current()


class Job:
    def __init__(self):
        self.id = secrets.token_urlsafe(12)
        from backend import principal

        self.principal = principal.current()  # whose job it is: any other principal's lookup or cancel finds nothing
        self.status, self.stage, self.stages_done = QUEUED, "", 0
        self.created = self.updated = time.time()
        self.result = None  # the body a synchronous call would return (success or failure)
        self.http_status = None
        self.cancel_requested = threading.Event()
        self.finished = threading.Event()

    def view(self):
        body = {"job_id": self.id, "status": self.status, "stage": self.stage, "stages_done": self.stages_done, "created": self.created, "updated": self.updated, "cancel_requested": self.cancel_requested.is_set()}
        if self.status in (SUCCEEDED, FAILED):
            body["result"], body["result_http_status"] = self.result, self.http_status
        return body


class JobManager:
    def __init__(self):
        self._jobs = {}  # the jobs this process runs; the records of every process are in the shared folder
        self._lock = threading.Lock()

    def _forget_old(self):
        now = time.time()
        for job_id, job in list(self._jobs.items()):
            if job.status in FINISHED and now - job.updated > JOB_TTL_SECONDS:
                del self._jobs[job_id]
                try:
                    _record_path(job_id).unlink(missing_ok=True)
                except OSError:
                    pass
        try:
            records = [(path, _read(path.stem)) for path in _directory().glob("*.json")]
            finished = sorted(((r["updated"], p) for p, r in records if r and r["status"] in FINISHED), key=lambda item: item[0])
            for path, record in records:
                if record is None and now - path.stat().st_mtime > 60:  # a corrupted or half-written record nobody is writing
                    path.unlink(missing_ok=True)
            remaining = len(records)
            for updated, path in [item for item in finished if now - item[0] > JOB_TTL_SECONDS]:
                path.unlink(missing_ok=True)
                remaining -= 1
            finished = [item for item in finished if now - item[0] <= JOB_TTL_SECONDS]
            while remaining > MAX_JOBS and finished:  # the oldest finished records go first; running ones never do
                finished.pop(0)[1].unlink(missing_ok=True)
                remaining -= 1
        except OSError:
            pass
        oldest = sorted((j for j in self._jobs.values() if j.status in FINISHED), key=lambda j: j.updated)
        while len(self._jobs) > MAX_JOBS and oldest:
            del self._jobs[oldest.pop(0).id]

    def submit(self, work, cleanup):
        """Starts `work()` (returns (http status, body)) on a thread and returns the Job at once. `cleanup()` always runs when the work ends, however it ends; the caller puts the slot release and the staged-file deletion in it."""
        job = Job()
        with self._lock:
            self._forget_old()
            self._jobs[job.id] = job
        _write(job)
        thread = threading.Thread(target=self._run, args=(job, work, cleanup), name=f"analysis-job-{job.id[:6]}", daemon=True)
        thread.start()
        return job

    def _run(self, job, work, cleanup):
        from backend import principal

        with principal.use(job.principal):  # the thread works as the principal that submitted the job: its sessions and cache entries are that principal's
            self._run_as_owner(job, work, cleanup)

    def _run_as_owner(self, job, work, cleanup):
        token = _current.set(job)
        try:
            check_cancelled()  # a cancel asked before the work started
            job.status = RUNNING
            _write(job)
            job.http_status, job.result = work()
            job.status = SUCCEEDED if job.http_status < 400 and isinstance(job.result, dict) and job.result.get("status") == "success" else FAILED
            if cancel_requested():  # cancelled after its last stage: the result is not offered
                job.status, job.result = CANCELLED, None
        except JobCancelled:
            job.status, job.result = CANCELLED, None
        except BaseException as error:  # a job never dies silently: it is failed with the reason
            job.status, job.http_status = FAILED, 500
            job.result = {"status": "failed", "feature": "analysis", "stage": "analysis", "detail": f"The analysis stopped unexpectedly ({type(error).__name__}).", "hint": "Try again; nothing was kept."}
        finally:
            _current.reset(token)
            try:
                cleanup()
            finally:
                job.updated = time.time()
                _write(job)  # the first terminal state stored wins (see _write)
                job.finished.set()

    def get(self, job_id):
        """The job: the live object when this process runs it, else the stored record of whichever process does (a job whose process is gone is marked failed first); None when there is no such job."""
        job = self._visible(self._get(job_id))
        return job

    @staticmethod
    def _visible(job):
        from backend import principal

        return job if job is not None and job.principal == principal.current() else None

    def _get(self, job_id):
        with self._lock:
            job = self._jobs.get(job_id)
        if job is not None:
            return job
        if not isinstance(job_id, str) or not job_id.replace("-", "").replace("_", "").isalnum():
            return None
        try:
            record = _read(job_id)
            if record is not None and record["status"] not in FINISHED and _owner_is_gone(record):
                record = _interrupt(job_id)
        except OSError:
            return None
        return _from_record(record) if record else None

    def cancel(self, job_id):
        """(job or None, whether the request took effect): a finished job is left as it is. The request is stored, so the process running the job sees it."""
        job = self.get(job_id)
        if job is None:
            return None, False
        if job.status in FINISHED:
            return job, False
        job.cancel_requested.set()
        with self._lock:
            local = job_id in self._jobs
        if local:
            _write(job)
        else:
            try:
                with locked(_record_path(job_id), timeout=10):
                    record = _read(job_id)
                    if record is None or record["status"] in FINISHED:
                        return (_from_record(record) if record else None), False
                    record["cancel_requested"] = True
                    path = _record_path(job_id)
                    path.write_text(json.dumps(record, default=str), "utf-8")
            except OSError:
                return job, False
        return job, True

    def erase_current(self):
        """Deletes the records and the in-memory jobs of the current learner (a running job is asked to cancel first); returns how many records were removed."""
        removed = 0
        with self._lock:
            own = [job for job in self._jobs.values() if job.principal == _principal_now()]
        for job in own:
            job.cancel_requested.set()
        try:
            for path in _directory().glob("*.json"):
                record = _read(path.stem)
                if record and record.get("principal", "") == _principal_now():
                    path.unlink(missing_ok=True)
                    removed += 1
        except OSError:
            pass
        with self._lock:
            for job in own:
                self._jobs.pop(job.id, None)
        return removed

    def active(self):
        """Jobs not yet finished, in any process (records whose owner is gone do not count)."""
        count = 0
        try:
            for path in _directory().glob("*.json"):
                record = _read(path.stem)
                count += bool(record) and record["status"] not in FINISHED and not _owner_is_gone(record)
        except OSError:
            with self._lock:
                return sum(1 for job in self._jobs.values() if job.status not in FINISHED)
        return count

    def counts(self):
        """{state: number of jobs} over the records of every process (a job whose owner is gone counts as failed, as `get` would report it)."""
        found: dict[str, Any] = {}
        for path in _directory().glob("*.json"):
            record = _read(path.stem)
            if record:
                state = FAILED if record["status"] not in FINISHED and _owner_is_gone(record) else record["status"]
                found[state] = found.get(state, 0) + 1
        return found

    def clear(self):
        """Forgets this process's jobs and deletes their records (those of other processes are left alone)."""
        with self._lock:
            ids = list(self._jobs)
            self._jobs.clear()
        for job_id in ids:
            try:
                _record_path(job_id).unlink(missing_ok=True)
            except OSError:
                pass


jobs = JobManager()
