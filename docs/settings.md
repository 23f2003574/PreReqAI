# Settings

Generated from `backend/settings.py` (`python -m backend.settings`); a test fails when this file differs. Every setting is an environment variable.

## Authentication

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `PREREQAI_API_TOKEN` | str | unset | Bearer token every /api/ request must present (unset: no authentication, local use). **Secret.** |
| `PREREQAI_API_TOKEN_NEXT` | str | unset | A second token accepted while the first is being rotated. **Secret.** |
| `PREREQAI_API_TOKENS` | list | unset | name:token,name:token: one token per learner; each learner's data is kept apart. **Secret.** |
| `PREREQAI_TOKEN_REGISTRY` | path | ~/.prereqai/tokens.json | file of managed learner tokens (salted hashes only; manage with python -m backend.token_registry tokens create|list|revoke|rotate); revocation applies without a restart. |
| `PREREQAI_REQUIRE_AUTH` | bool | off (the container image sets 1) | Refuse every /api/ request when no usable token is configured; also turns the default request budgets on. |
| `PREREQAI_AUTH_MAX_FAILURES` | int | 10 | Wrong tokens one client may send per lockout window before it is throttled. |
| `PREREQAI_AUTH_LOCKOUT_SECONDS` | float | 60 | Length of the wrong-token window. |
| `PREREQAI_AUTH_DIR` | path | per-user temp folder | Where the wrong-token counters shared by worker processes are kept. |
| `PREREQAI_PUBLIC_DOCS` | bool | off | Keep /openapi.json, /docs and /redoc open while a token is configured (off: they need the token too). |

## Network

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `PREREQAI_TRUSTED_PROXY` | bool | off | Count clients by the last X-Forwarded-For entry (set it only behind one reverse proxy). |
| `PREREQAI_TRUSTED_HOSTS` | list | loopback names | Extra Host header names (name or name:port) the server answers to. |
| `PREREQAI_CORS_ORIGINS` | list | none | Browser origins allowed to call the API. |
| `PREREQAI_ALLOW_TESTSERVER` | bool | off | Accept the test client's Host header (test suite only). For tests only. |

## Rate limits

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `PREREQAI_RATE_ANALYZE` | int | off; 10 when authentication is required | Analyses per window per client (0: unlimited). |
| `PREREQAI_RATE_QUESTION` | int | off; 30 when authentication is required | Tutor questions per window per client (0: unlimited). |
| `PREREQAI_RATE_IMPORT` | int | off; 10 when authentication is required | Profile imports per window per client (0: unlimited). |
| `PREREQAI_RATE_DIAGNOSTIC` | int | off; 120 when authentication is required | Diagnostic questions and answers per window (0: unlimited). |
| `PREREQAI_RATE_QUIZ_ANSWER` | int | off; 120 when authentication is required | Paper-quiz answers per window (0: unlimited). |
| `PREREQAI_RATE_REVIEW_GRADE` | int | off; 120 when authentication is required | Review answers and grades per window (0: unlimited). |
| `PREREQAI_RATE_PLAN_START` | int | off; 30 when authentication is required | Plan starts per window (0: unlimited). |
| `PREREQAI_RATE_WINDOW_SECONDS` | float | 60 | Length of the request-budget window. |
| `PREREQAI_RATE_DIR` | path | per-user temp folder | Where the request counters shared by worker processes are kept. |

## Storage

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `PREREQAI_SESSION_DIR` | path | unset (sessions in memory only) | Folder of saved sessions. |
| `PREREQAI_SESSION_MAX_AGE_DAYS` | float | 30 | Days without activity before a saved session expires (0: never). |
| `PREREQAI_MAX_SAVED_SESSIONS` | int | 200 | Saved sessions kept per learner, oldest deleted first (0: unlimited). |
| `PREREQAI_PROFILE_DIR` | path | unset (learner profiles off) | Folder of learner profiles and custom concepts. |
| `PREREQAI_EXPORT_KEY_DIR` | path | the profile folder, else ~/.prereqai | Where the secret key that gives one learner one pseudonym in every attempt-log export is kept (private, never exported). |
| `PREREQAI_CUSTOM_CONCEPTS` | path | custom_concepts.json in the profile folder | File of the learner's confirmed custom concepts. |
| `PREREQAI_ANALYSIS_CACHE_DIR` | path | unset (memory only) | Folder of cached analyses. |
| `PREREQAI_ANALYSIS_CACHE_MAX_ENTRIES` | int | built-in limit | Cached analyses kept on disk. |
| `PREREQAI_CACHE_DIR` | path | per-user cache folder | Folder of downloaded papers (arXiv and PDF links). |

## Jobs

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `PREREQAI_JOBS_DIR` | path | per-user temp folder | Where asynchronous analysis job records are kept, shared by worker processes. |
| `PREREQAI_SLOTS_DIR` | path | per-user temp folder | Where the analysis-slot files shared by worker processes are kept. |
| `PREREQAI_MAX_CONCURRENT_ANALYSES` | int | number of CPUs, 1 to 4 | Analyses allowed at once on this computer. |
| `PREREQAI_PORTABLE_LOCKS` | bool | off | Use lock files instead of the operating system's file locks. |

## Observability

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `PREREQAI_METRICS_DIR` | path | per-user temp folder | Where each worker's metric counters are written for /metrics to merge. |

## Analysis

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `PREREQAI_MAX_ANALYSIS_SECONDS` | float | unset | Time limit of one analysis. |
| `PREREQAI_MAX_PDF_PAGES` | int | 1000 | Longest PDF accepted, in pages. |
| `PREREQAI_MAX_PAGE_PIXELS` | int | 200000000 | Largest page, in pixels, that is rendered. |
| `PREREQAI_MAX_WORKER_OUTPUT_MB` | int | 256 | Largest result the PDF worker may return. |
| `PREREQAI_PARSE_MEMORY_MB` | int | 2048 | Memory limit of the PDF worker. |
| `PREREQAI_PARSE_SECONDS` | float | 600 | Time limit of the PDF page check. |
| `PREREQAI_WORKER_SECONDS` | float | 600 | Time limit of the PDF worker. |
| `PREREQAI_PARSE_INPROCESS` | bool | off | Read PDFs in the server process instead of the isolated worker (test suite only). For tests only. |
| `PREREQAI_TABLE_WORKERS` | int | up to 4 | Processes for table extraction (1: off). |
| `PREREQAI_OCR_LANGS` | str | eng | Tesseract languages for scanned pages. |

## Ingestion

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `PREREQAI_PDF_URL_MAX_MB` | float | 50 | Largest PDF downloaded from a link. |
| `PREREQAI_PDF_URL_TIMEOUT_SECONDS` | float | 30 | Time limit of a PDF download. |
| `PREREQAI_ALLOW_HTTP_PDF_URLS` | bool | off | Allow plain http links (https only by default). |

## Tutor

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `PREREQAI_RETRIEVAL` | choice | hybrid | Passage search: hybrid, or lexical only. |
| `PREREQAI_TUTOR_PROVIDER` | choice | built-in | Tutor: the built-in one, or gemini (needs GEMINI_API_KEY and google-genai). |
| `PREREQAI_GEMINI_MODEL` | str | gemini-2.5-flash | Gemini model used when the tutor provider is gemini. |
| `PREREQAI_TUTOR_MAX_OUTPUT_TOKENS` | int | built-in limit | Longest tutor answer requested from the provider. |
| `PREREQAI_TUTOR_TIMEOUT_SECONDS` | float | built-in limit | Time limit of one provider call. |

## Api

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `PREREQAI_VALIDATE_RESPONSES` | bool | off | Check every modelled 200 JSON response against its documented model and answer 500 (stage response_validation, field locations only, never values) on a mismatch; for tests, CI and staging. |
| `PREREQAI_ENABLE_RECOVERY_API` | bool | off | Mount the agent-task recovery-decision API (imports about 260 more modules). |

