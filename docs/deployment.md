# Deployment

```bash
docker build -t prereqai .
docker run --rm -p 127.0.0.1:8000:8000 -e PREREQAI_API_TOKEN="$(openssl rand -hex 24)" \
  --read-only --tmpfs /tmp -v prereqai-data:/data prereqai
```

- The image is built from `python:3.13-slim` pinned by digest and installs `requirements.lock` with `--require-hashes` (docs/dependencies.md). Update the digest with the base image's new one when you
  want a newer Python patch release: `docker buildx imagetools inspect python:3.13-slim`.
- The server runs as the unprivileged user `10001`. With `--read-only` the only writable places are `/data` (the volume: sessions, profiles, analysis and download caches) and `/tmp` (lock, slot, job,
  authentication and rate-limit files; a `--tmpfs`). The `/data` directory is created `0700` for that user, so a volume must be owned by uid 10001.
- Authentication is required by default (`PREREQAI_REQUIRE_AUTH=1`): without `PREREQAI_API_TOKEN` every `/api/` request answers 503. `/health` stays open and is the container's healthcheck.
- Request budgets are on by default with authentication required: per client (or, with `PREREQAI_API_TOKENS`, per principal) and 60-second window, analyses 10, tutor questions 30, profile imports 10, diagnostic questions and answers 120,
  paper-quiz answers 120, review answers and grades 120 and plan starts 30. Change one with `PREREQAI_RATE_ANALYZE`, `_QUESTION`, `_IMPORT`, `_DIAGNOSTIC`, `_QUIZ_ANSWER`, `_REVIEW_GRADE` or `_PLAN_START` (and `PREREQAI_RATE_WINDOW_SECONDS`);
  an explicit `0` turns that class's limit off. `/ready` answers a caller without a valid token with the status only.
- Other settings (`PREREQAI_RATE_*`, `PREREQAI_MAX_CONCURRENT_ANALYSES`, `PREREQAI_TRUSTED_HOSTS`, `PREREQAI_TRUSTED_PROXY`) are passed with `-e`; see the README's deployment settings.

- The recovery-decision HTTP API (`/api/tasks/.../recovery-decision`) belongs to the agent-task recovery subsystem, not to the learning workflow. It is off unless `PREREQAI_ENABLE_RECOVERY_API=1` is set (importing it loads about 260 more modules); the `recovery-decision` CLI commands do not need the setting.
- Saved sessions are bounded per learner: `PREREQAI_MAX_SAVED_SESSIONS` (default 200; `0` is unlimited) keeps each learner's newest sessions and deletes their oldest, and the expiry sweep (`PREREQAI_SESSION_MAX_AGE_DAYS`) covers every learner's folder, not only that of the learner whose request triggers it. A saved session is about 200 KB.
- A learner can take their data out and remove it: `GET /api/me/export` (profiles with quiz history, session summaries, custom concepts; at most 8 MB, `truncated` names a list that was cut) and `DELETE /api/me/data?confirm=true` (sessions, profiles, custom concepts, jobs and cached analyses; repeating it is safe). Both act on the authenticated learner's data only.
- Every setting, its type, default and meaning is listed in `docs/settings.md` (generated from `backend/settings.py`). A mistyped `PREREQAI_*` variable, or one with an unusable value, is named in the server log at start-up and in the detailed `/health`.
