"""Asynchronous analysis jobs: submit a paper, get a job id at once, poll its status and stage, cancel it.

`POST /api/prerequisites/analyze` with the header `Prefer: respond-async` (or the form field `async=true`) takes an analysis slot (backend/analysis_slots.py: a request that finds none is refused with 503 as before), copies the upload, starts the analysis on
a thread of its own and answers 202 with a job id; the request is not held open. `GET /api/prerequisites/jobs/{id}` reports queued, running, succeeded, failed or cancelled, the pipeline stage it is in and, when it has finished, the same body the
synchronous call returns. `DELETE /api/prerequisites/jobs/{id}` asks for a cancellation, which takes effect at the next pipeline stage (a stage already running finishes first); a finished job cannot be cancelled. Whatever way a job ends (success, failure,
cancellation, an unexpected error) its slot is released and its staged upload deleted exactly once. Jobs are kept in memory (at most MAX_JOBS, finished ones for JOB_TTL_SECONDS): they do not survive a server restart, and with several server processes
a job is polled from the process that accepted it. The synchronous call (no Prefer header) is unchanged."""
import contextvars
import secrets
import threading
import time

MAX_JOBS, JOB_TTL_SECONDS = 200, 3600.0
QUEUED, RUNNING, SUCCEEDED, FAILED, CANCELLED = "queued", "running", "succeeded", "failed", "cancelled"
FINISHED = (SUCCEEDED, FAILED, CANCELLED)

_current = contextvars.ContextVar("analysis_job", default=None)


class JobCancelled(BaseException):
    """Raised inside a running analysis at a stage boundary once its job was cancelled. A BaseException so no `except Exception` of the pipeline can turn it into a failure result."""


def report_stage(name):
    """Called by the pipeline before each stage: records the stage on the job this thread is running (if any) and stops the analysis when the job was cancelled."""
    job = _current.get()
    if job is not None:
        job.stage = name
        job.stages_done += 1
        job.updated = time.time()
        if job.cancel_requested.is_set():
            raise JobCancelled()


def cancel_requested():
    """Whether the job this thread is running was asked to cancel (False for every other caller)."""
    job = _current.get()
    return job is not None and job.cancel_requested.is_set()


def check_cancelled():
    """Raises JobCancelled when the job this thread is running was cancelled: called inside long loops (OCR pages, table pages) and while waiting for a worker, so a cancel does not wait for a stage to end."""
    if cancel_requested():
        raise JobCancelled()


class Job:
    def __init__(self):
        self.id = secrets.token_urlsafe(12)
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
        self._jobs = {}
        self._lock = threading.Lock()

    def _forget_old(self):
        now = time.time()
        for job_id, job in list(self._jobs.items()):
            if job.status in FINISHED and now - job.updated > JOB_TTL_SECONDS:
                del self._jobs[job_id]
        finished = sorted((j for j in self._jobs.values() if j.status in FINISHED), key=lambda j: j.updated)
        while len(self._jobs) > MAX_JOBS and finished:
            del self._jobs[finished.pop(0).id]

    def submit(self, work, cleanup):
        """Starts `work()` (returns (http status, body)) on a thread and returns the Job at once. `cleanup()` always runs when the work ends, however it ends; the caller puts the slot release and the staged-file deletion in it."""
        job = Job()
        with self._lock:
            self._forget_old()
            self._jobs[job.id] = job
        thread = threading.Thread(target=self._run, args=(job, work, cleanup), name=f"analysis-job-{job.id[:6]}", daemon=True)
        thread.start()
        return job

    def _run(self, job, work, cleanup):
        token = _current.set(job)
        try:
            if job.cancel_requested.is_set():
                raise JobCancelled()
            job.status = RUNNING
            job.http_status, job.result = work()
            job.status = SUCCEEDED if job.http_status < 400 and isinstance(job.result, dict) and job.result.get("status") == "success" else FAILED
            if job.cancel_requested.is_set():  # cancelled after its last stage: the result is not offered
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
                job.finished.set()

    def get(self, job_id):
        with self._lock:
            return self._jobs.get(job_id)

    def cancel(self, job_id):
        """(job or None, whether the request took effect): a finished job is left as it is."""
        job = self.get(job_id)
        if job is None:
            return None, False
        if job.status in FINISHED:
            return job, False
        job.cancel_requested.set()
        return job, True

    def active(self):
        with self._lock:
            return sum(1 for job in self._jobs.values() if job.status not in FINISHED)

    def clear(self):
        with self._lock:
            self._jobs.clear()


jobs = JobManager()
