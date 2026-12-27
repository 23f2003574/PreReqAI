# Using PreReqAI

The full guide, moved here from the README. Start with the [README](../README.md) for the quick start.

## Quickstart

Requires Python 3.10 or newer. From the repository root (on Windows, activate the environment with `.venv\Scripts\activate` instead of `source .venv/bin/activate`, and use `py -m venv .venv` if `python` is not found):

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# First run: analyse the bundled sample paper (no API keys or network needed)
python -m backend.cli prerequisites analyze examples/prerequisites/sample-paper.pdf
```

You should see `Analysed 'Attention Is All You Need (PreReqAI sample paper)'` with concept and
prerequisite counts, and exit code 0. Add `--json` for the full report, or pass your own paper PDF.

The commands above must run from the repository root (outside it, Python reports `No module named 'backend'`). From another directory, point `PYTHONPATH` at the checkout: `PYTHONPATH=/path/to/PreReqAI python -m backend.cli prerequisites analyze paper.pdf` (for the server, `uvicorn backend.main:app --app-dir /path/to/PreReqAI`).

The same workflow over HTTP:

```bash
uvicorn backend.main:app --port 8000
curl -F "paper=@examples/prerequisites/sample-paper.pdf;type=application/pdf" \
    http://127.0.0.1:8000/api/prerequisites/analyze
```

With the server running, open `http://127.0.0.1:8000/` for a small web interface: upload a PDF or enter an arXiv link / DOI (and, optionally, concepts you already know) to see the paper's details, detected concepts, prerequisite gaps and the study plan. It is one static page (`backend/web/index.html`, no build step) that calls the same endpoints as the API sections below. It can: analyse a PDF, an arXiv link, a DOI or a direct PDF link, with optional known concepts and daily study hours; show the paper's details, detected concepts, prerequisite gaps (with importance) and the terms PreReqAI does not analyse; show the study plan with a **Studied** checkbox (and undo) and an **I already know this** button (and undo) per step, readiness and remaining preparation time, and download the plan as Markdown; show the **day-by-day study schedule** built by the server; **ask the built-in tutor a question** (with the no-model warnings below); take the **practice quiz** (choose a topic from the list the server sends: the paper's concepts and the prerequisites in your plan; one open-ended question at a time, reveal the answer, mark "I knew it" / "I missed it" yourself, a round through all of a topic's questions ends with your score and the server's mastery; a question left unanswered is offered again after a reload), with a "you may already know this" suggestion you can accept or dismiss (nothing is marked known automatically); and, after a reload, restore the session (its id is kept in the browser's local storage; the server holds the progress). These behaviours are covered by tests of the page's text and of the API it calls and by a JavaScript syntax check; the page has **not** been exercised in a real browser by an automated test.

To call the API from a browser app on another origin, set `PREREQAI_CORS_ORIGINS=https://app.example.com` (comma separated; unset by default, so no cross-origin access).

The server is built for one learner on their own computer, so it protects itself from web pages the learner visits (`backend/security.py`):
- **Host validation (DNS rebinding):** only `localhost`, `127.0.0.1` and `[::1]` (any port) are answered; any other `Host` gets 403. Behind a reverse proxy or on a named machine, list the names in `PREREQAI_TRUSTED_HOSTS` (comma separated, `name` or `name:port`). `X-Forwarded-Host` and similar headers are never trusted.
- **Origin validation:** a POST, PUT, PATCH or DELETE with an `Origin` must come from the page's own origin or one in `PREREQAI_CORS_ORIGINS`, otherwise 403 (so does `Origin: null`). Without an `Origin` it is allowed unless the browser marks it `Sec-Fetch-Site: cross-site`; curl, the CLI and tests send neither header.
- **Content type:** request bodies must be JSON, multipart or form-encoded (415 for `text/plain` and the like); a profile import must be `application/json`.
- Responses carry `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy` and a `Content-Security-Policy` that lets only the page's own script (identified by a per-response nonce) run.

Send the form field `diagnostics=true` with the upload to get the same per-stage timings and statistics as the CLI's `--diagnose` in a `diagnostics` object of the result (also on failures, where it names the stage that failed).

`GET /health` answers `{"status": "ok", "service": "PreReqAI", "version": ...}` for load balancers and uptime checks.

There is no config file or required environment variable. Optionally, set `PREREQAI_MAX_ANALYSIS_SECONDS=60` to stop any HTTP analysis that runs longer than that (checked between stages, like the CLI's `--max-seconds`; the request then answers 413 `limit_exceeded` (OCR of scanned pages may use at most half of that time: it stops before the next scanned page, keeps every page read so far and the `warnings` say the analysis is partial); unset by default; a value that is not a positive number applies no limit and says so in each analysis's `warnings`). Optionally, set `PREREQAI_CACHE_DIR=/some/dir` to keep downloaded arXiv and DOI papers in one fixed place (`/some/dir/arxiv`, `/some/dir/doi`; a leading `~` is expanded, blank means unset) instead of a `cache/` folder in whichever directory the command runs from. Optionally, set `PREREQAI_SESSION_DIR=/some/dir` to keep HTTP sessions on disk (one JSON file each, in the versioned format described in `docs/session-format.md`, older pickle files are converted when loaded; keep the directory private; a leading `~` is expanded, a blank value turns saving off) so they survive a server restart; if the directory cannot be written the analysis still succeeds and its `warnings` say the session will not survive a restart; saved sessions expire after 30 days without activity (`PREREQAI_SESSION_MAX_AGE_DAYS=N` changes that, `0` keeps them forever; a value that is not a non-negative number, such as `7d`, keeps the 30-day default and says so in each analysis's `warnings`). The server keeps at most 500 sessions in memory (the oldest are dropped; with `PREREQAI_SESSION_DIR` set they are restored from disk when requested, otherwise they are gone and answer 404). `DELETE /api/session/{session_id}` removes a session and its saved file. A saved file that can no longer be read (corrupt, or from another version) answers 404 "Session could not be restored" with a hint, and `DELETE` clears it. `GET /api/session` lists the sessions the server knows (newest first), including saved ones after a restart. The only options for your own papers are

**Browser tests of the web page.** The page is also tested in a real browser (Chromium through Playwright): upload, recommendations, progress, tutor, quiz, restore after a reload and error states, against the real server, offline and without any LLM. To run them locally: `pip install -r requirements-browser.txt`, `python -m playwright install chromium`, then `python -m pytest -m browser backend/tests/test_browser_web_workflow.py` (`PREREQAI_CHROMIUM=/path/to/chromium` uses a browser you already have). Without Playwright or a browser these tests are skipped and every other test is unaffected; CI runs them as the separate `browser` job.

**Questions about this paper.** `GET /api/session/{id}/paper-quiz` serves fill-in-the-blank questions made from the paper's own verified evidence sentences (the sentence is an exact quotation of the page it cites, with one concept term hidden: at least 5 for each benchmark paper, at most 12). `POST .../paper-quiz/reveal` answers with the term, the quotation, its page and section (and whether an optional `attempt` matches); `POST .../paper-quiz/outcome` records `knew`/`missed` once per question. The questions are separate from the global concept questions (their ids start with `paper~`), their outcomes count toward the concept's mastery and, with a learner profile, enter spaced review (`GET /api/review`); the page has a **Questions about this paper** panel. Nothing is generated by a model: a paper with no suitable sentence has no questions and says so.

**Learner profile (optional, off by default).** So you do not repeat what you know for every paper, a profile keeps the subjects you know or have studied. CLI: `python -m backend.cli prerequisites analyze paper.pdf --profile me.json` (created if missing; add `--known`/`--studied` as usual). Server: set `PREREQAI_PROFILE_DIR=/some/private/dir` and send an optional `profile` form field (a name of 1 to 64 letters, digits, hyphens or underscores; `default` if omitted); each name is its own file `<name>.json`, so profiles never mix, and without the variable `profile` is ignored with a warning. It is for the local, single-user setup: there are no accounts or authentication, so keep the directory private. A profile is `{"format": "prereqai-learner-profile", "schema_version": 2, "known": [...], "studied": [...], "quiz": {...}}` (version 1 files, which have no `quiz`, are read as they are and become version 2 when next saved). `quiz` keeps each answered question's history and its next review time, so quiz results carry across sessions and papers: a question you knew comes back after 1, 3, 7, 14, 30 and 60 days on later correct answers (half as long when you have missed it as often as you knew it), a missed one after 4 hours. See what is due with `GET /api/review?profile=me`, `python -m backend.cli prerequisites review --profile me.json`, or **Show reviews due** on the page. Its subjects are analysed together with the explicit ones (explicit values add to it and never remove from it; a subject that is both known and studied counts as known; subjects the paper's plan does not contain are simply not needed there). After a successful analysis your progress is added to the file (subjects PreReqAI does not know are not saved, and the response says so; the CLI JSON and the API add a `profile` object). Names are stored once, in PreReqAI's spelling, and saved atomically, so an interrupted save keeps the previous file. A file that is missing is empty; one that is malformed, wrongly typed, or from a newer version produces a warning, is used for nothing and is **never overwritten** (repair or delete it by hand). To forget a subject, edit the file; to turn profiles off, omit `--profile` or unset `PREREQAI_PROFILE_DIR`.
**OCR tests.** The OCR code is unit-tested with stand-in recognisers (they prove the logic around the engine, not the engine). `python -m pytest -m tesseract backend/tests/test_tesseract_integration.py` runs the real Tesseract engine on generated scans (upright, rotated 90/180/270 degrees, noisy, a scanned region beside a text layer, the page budget, language data); it needs the `tesseract` binary and English data and is skipped, with the reason shown, without them. The CI `ocr` job installs both, sets `PREREQAI_REQUIRE_TESSERACT=1` (a missing engine then fails instead of skipping) and fails if any of its tests was skipped.

CLI limits (both optional, off by default):

```bash
python -m backend.cli prerequisites analyze my-paper.pdf --max-file-mb 20 --max-seconds 60
```

Hitting either limit stops the analysis with exit code 123.

Already know a concept? Leave it out of the study plan with `--known "Linear Algebra"` (repeat the flag for
several, or separate names with commas, as in `--studied "Probability,Calculus"`; over HTTP, repeat the `known` form field). A name that is not in the plan is reported as a warning.
To track progress from the command line, re-run the analysis with `--studied Probability` (repeatable) for the
concepts you have finished; they stay in the plan, are marked `studied` in the summary, and count toward readiness (the summary also shows the hours left). Over HTTP, send the `studied` form field (repeatable) with the upload, or mark a planned concept as studied later with
`POST /api/prerequisites/sessions/{session_id}/studied?concept=Probability` (and drop a concept you already know from the plan of an existing session with `POST /api/prerequisites/sessions/{session_id}/known?concept=Probability`; repeating the request is harmless, and `DELETE` on the same URL puts a mistakenly dropped concept back into the plan); `GET /api/session/{session_id}`
then shows the updated `study_progress`, `readiness` and `prerequisite_tree` (studied concepts marked). It also lists `next_resources`: the study links for the planned concepts not yet studied, in study order.

Add `--tree` to `analyze` to print the prerequisite tree (each paper concept expanded into what it needs, with known/covered and studied concepts marked). `analyze` and `ask` also take an arXiv link, `arXiv:1706.03762` or a DOI in place of a PDF path; the paper is downloaded first.

**Direct PDF links.** Any other `https://` link is treated as a direct link to a PDF (for example a paper on ACL Anthology, OpenReview or a university site) by `analyze`, `ask` and the HTTP `source` field. It is downloaded with these safeguards: only addresses on the public internet are contacted (loopback, private and link-local addresses are refused, the address is looked up once and that address is the one connected to, and every redirect is checked the same way); plain `http://` is refused unless `PREREQAI_ALLOW_HTTP_PDF_URLS=1` is set, which exposes the download to tampering on the network, so use it only on a trusted network; the download is capped at `PREREQAI_PDF_URL_MAX_MB` (default 50) and `PREREQAI_PDF_URL_TIMEOUT_SECONDS` (default 30); and the content must really be a complete, readable PDF whatever the link ends in. The download then goes through the normal PDF analysis. Links through an HTTP proxy are not supported: the connection is made directly.

To see where to study each remaining concept, add `--resources` to `analyze`: it lists a curated course or article (with link and hours) for every concept in the plan you have not yet marked studied.

The `--json` report's `prerequisite_tree` expands each paper concept into the chain of what it needs (`{concept, satisfied, studied, prerequisites}`; `satisfied` is true for concepts you already know or the paper covers, `studied` for concepts you have marked studied, and it follows `/studied` updates), so you see Transformer -> Attention -> Linear Algebra rather than a flat list.

The `--json` report's `concept_evidence` shows why each concept was detected (`{concept, domain, occurrences, mentioned_once}`, most-mentioned first; bibliography mentions are not counted), so you can check the detection against the paper: a concept mentioned once may be only a passing reference.

The `--json` report also lists each extracted equation under `equations`, with the detected concepts discussed just before it (`{id, expression, section, concepts}`), so you can see which concepts to know before the mathematics.

Tell PreReqAI how long you can study each day with `--hours-per-day 2` (CLI) or the `hours_per_day` form field (HTTP): a number above 0 and
at most 24, default 3. The recommended days and a day-by-day `study_time.schedule` follow it (the saved plan lists the schedule too); the schedule
puts essential prerequisites before supporting ones, but never before a subject they depend on in the prerequisite rule table.

**Deadlines and calendars.** `--deadline 2026-12-31 [--study-days mon,tue,wed,thu,fri] [--ics-file plan.ics]` (CLI) or `GET /api/session/{id}/calendar?deadline=...&weekdays=...&today=...` lays the remaining plan out on real dates and says whether it is achievable (or the extra daily hours needed and the date you would finish); studied concepts are not scheduled, and asking again with a later `today` (and `start`, the day the plan began) lists the work planned for the days you missed (`missed_sessions`) and lays it out again from today in the same order. `GET /api/session/{id}/calendar.ics?timezone=Europe/Berlin&start_time=18:30` downloads it as an iCalendar file (one event per item, UTC times). Without these options nothing changes: the hours-per-day schedule above is as before.

**Several processes.** Learner profiles, saved sessions and the analysis cache are written under an exclusive file lock (`backend/filelock.py`), so several server workers, or the CLI beside the server, can use the same directories without losing each other's updates (four processes recording 100 quiz answers keep all 100). The lock files live in a per-user `prereqai-locks-*` folder of the system temporary directory, not in your data directories, and the system releases them if a process dies; waiting more than 30 seconds raises an error instead of hanging. POSIX uses `fcntl.flock`; Windows uses `msvcrt.locking`, which is implemented but has not been run in this project's tests (CI is Linux). Each saved session carries a `version`. Sessions are held in each worker's memory, so a worker reads another worker's change only when it saves: at that moment, if the file's version moved on, the two copies are merged (`backend/session/session_merge.py`) instead of the file being overwritten: studied concepts, concepts marked known, dismissed suggestions and quiz attempts from both are kept, and a plan start both workers changed differently is reported as a conflict (the saving worker's value wins and it is logged). Reads in a worker that has not saved can still show a session without the other worker's latest change. A session saved before versions existed loads as version 0.

To keep the plan, add `--plan-file plan.md` to `analyze`: it saves a Markdown checklist (studied concepts ticked, with study links and a one-line reason each concept is needed). Progress then carries over between runs: `--resume plan.md` marks every concept ticked in that saved plan as studied and keeps the concepts it records as already known (`--known`) out of the plan (it combines with `--studied`, and `--resume plan.md --plan-file plan.md` updates the same file). Over HTTP, `GET /api/session/{session_id}/plan` returns the same checklist as `text/markdown`, and uploading that file as the `resume` form field of `POST /api/prerequisites/analyze` restores the progress (a file that is not a saved plan is rejected with 422).

To ask a question without running a server, use `python -m backend.cli prerequisites ask paper.pdf "Why do I need calculus?"`
(add `--json` for machine-readable output; `--known`, `--studied` and `--resume` work as for `analyze`, so answers such as "What should I learn first?" reflect your progress). It analyses the paper and answers from the analysis; the same no-model limitation applies and is
printed as a warning.

Releasing? Follow [docs/release-checklist.md](release-checklist.md). Run `python -m backend.cli --help` for every command, and `python -m pytest backend/tests` for the test suite (`python -m pytest -m prereqai` runs just the PreReqAI product tests) (first `pip install -r requirements-dev.txt`, which adds pytest on top of the runtime requirements; run it from the repository root; a few tests, such as the arXiv download, need network access).

### What the analysis tells you about the paper's layout

- If a line inside a section looks like a heading the parser did not recognise (a short title-cased line after a sentence end), the analysis adds a `warnings` entry naming it and the section it sits in. The text is still analysed; it is only filed under the previous section. Single-word headings are not reported.
- Pages with two or three columns whose lines were written alternately are read column by column; a full-width line (title, abstract, caption) separates runs. Four or more columns are not handled.
- A PDF with no extractable text (a scan) is reported in `warnings`; pages that are scans are read with OCR when Tesseract is installed (PyMuPDF's OCR; the warning says which pages were recognised, and which could not be read when it is missing or fails). Recognition errors are possible, and OCR is not run on pages that already have text. **Status: the OCR code path is implemented and tested only with an injected recogniser; CI does not install Tesseract and no real scanned paper has been run through it, so a real Tesseract run is unverified.**
- How well detection works: `python -m backend.prereqai_eval` scores the detectors on six short synthetic texts (see `backend/prereqai_eval/README.md`). It does not read PDFs and is **not** evidence about real papers; no real published paper has been validated yet.
- When the PDF metadata has no author, the author block on page one is read, including blocks with affiliation lines between authors; it is a heuristic and may answer "Unknown Author".

## Prerequisite Explorer

Upload a research paper to receive:

- Required prerequisite concepts
- Missing knowledge analysis
- Personalized learning plan
- Curated learning resources
- Estimated preparation time
- Difficulty assessment
- Readiness tracking

## Concept coverage

> **Current limitation:** PreReqAI recognises only the concepts in its built-in registry (`backend/concepts/concept_registry.py`) and the
> prerequisite rules written for them. A concept a paper uses that is not in the registry is not detected, gets no prerequisites and does not
> appear in the study plan: an empty or short plan means "nothing registered was found", not "the paper needs nothing else". A term the
> paper defines with an acronym ("Graph Isomorphism Network (GIN)") that the registry does not know is listed in the report's `not_analysed_terms`
> (at most 20; `not_analysed_total` counts them all), in the CLI summary and on the web page, as detected but unsupported. Other unregistered
> concepts are not found. A paper in which no concept at all is detected gets its own warning.

A prerequisite is reported as covered by the paper only when it has at least three mentions and at least one of them is in a section where
a paper teaches what it builds on (Background, Preliminaries, Notation, Problem setup, Method, Approach, Model, Architecture, Theory). Mentions in
Related Work, References and acknowledgements are not counted, and a section with an unrecognised or missing title can add mentions but never makes
a prerequisite covered by itself. Each entry of `missing_prerequisites` lists where the mentions are in `sections`.

## Interactive Learning

> **Current limitation:** no tutoring model is configured by default (the optional Gemini tutor below is off until you enable it). A question about a concept of the paper is answered
> with that concept's built-in definition and, for a prerequisite, why it is needed; a question about what a paper concept needs ("Which prerequisites does Softmax need?") lists what it builds on; a question about the paper's concepts ("Which concepts does this paper cover?") , the extracted equations ("Which equations are in the paper?") or your progress ("How much have I completed?") is answered from the analysis; a practice request ("Quiz me on Softmax", or just "Quiz me") returns the built-in practice questions with answers (every registry concept has them, the nine prerequisite subjects do not: those are quizzed only through the interactive quiz; any other topic says there are none); a paper-level study question ("What should I learn first?", "How long will this take?", "How difficult is it?", "Am I ready to read this?") is answered from the learning plan, study-time estimate and difficulty; any other question gets the placeholder
> "A tutoring model has not yet been configured." Either way the response says so in `warnings`, and `supporting_concepts` /
> `supporting_sections` show where the paper covers the question. From the command line:
> `python -m backend.cli prerequisites ask paper.pdf "What is attention?"`.

### Optional Gemini tutor (off by default)

The built-in tutor above is the default and the fallback; nothing changes unless you opt in. To let Google's Gemini explain a question from the analysis:

```bash
pip install google-genai                      # optional: not in requirements.txt; the official SDK (not the deprecated google-generativeai)
export GEMINI_API_KEY=...                     # the only place the credential is read; it is never logged, stored or returned
export PREREQAI_TUTOR_PROVIDER=gemini         # a key alone never turns it on
# optional: PREREQAI_GEMINI_MODEL (default gemini-2.5-flash), PREREQAI_TUTOR_TIMEOUT_SECONDS (default 20), PREREQAI_TUTOR_MAX_OUTPUT_TOKENS (default 600, 64-4096)
```

- **What is sent to Google:** the question, the paper's title and concept names, built-in definitions and prerequisites of the concepts the question names, at most four excerpts of 600 characters from the sections that discuss them, and the study plan's step names. Not the whole paper, and no session history. A quiz request ("Quiz me on ...") is always answered from the quiz bank.
- **Cost and data use:** Gemini API use may be charged. Google's terms say content sent on the free tier may be used to improve its products and content sent on a paid tier is not; check Google's current terms and do not send confidential or sensitive papers or learner data without a deployment decision.
- **Safety:** the paper is treated as untrusted text. It reaches the model only as quoted data after fixed instructions, the model is given no tools, and its reply must be one JSON object that passes validation (bounded text, only offered concept names) before it is shown. A malformed reply is rejected. This reduces, but cannot eliminate, the chance that a hostile paper steers a model's wording; every generated answer carries a warning to check it against the paper.
- **Failures:** a missing key or package, a rate limit (HTTP 429), a timeout, an authorisation error, a provider error or a malformed reply falls back to the built-in tutor's answer, and the response's `warnings` and the answer's `notes` say why. Each response has a `provider` field (`built-in` or `gemini:<model>`).
- **Verification status:** implemented and tested with a fake client only (`test_prereqai_gemini_tutor.py`: no network, no key). **No live Gemini request has been made**, so the SDK call (`generate_content` with a dict config and `http_options={"timeout": ms}`), the response handling and the default model name `gemini-2.5-flash` are unverified against the live service; the model name was confirmed only from a search-result snippet of Google's model page, not from the current model list (the documentation site was not reachable), so check it and set `PREREQAI_GEMINI_MODEL` if Google has replaced it.

After prerequisite analysis, learners can begin an interactive tutoring session.

Features include:

- Context-aware question answering
- Multiple pedagogical teaching strategies
- Adaptive quizzes
- Learning gap analysis
- Personalized recommendations
- Persistent learning sessions

## Navigation History

Every navigation event is recorded during exploration.

Example:

```
Attention
        │
        ▼
Equation (3)
        │
        ▼
Figure 2
        │
        ▼
Experiment 1
        │
        ▼
Related Paper
        │
        ▼
Navigation Timeline
```

## Personalized Navigation

Navigation recommendations adapt to the learner's exploration history.

Example:

```
Attention
        │
        ▼
Recommended:

• Equation (3)
• Figure 2
• Experiment 1
        │
        ▼
Continue Exploration
```

## Research Navigation Pipeline

Every navigation request follows a unified execution flow.

```
Navigation Request
        │
        ▼
Paper Navigator
        │
        ▼
Specialized Navigator
        │
        ▼
Navigation History
        │
        ▼
Recommendation Engine
        │
        ▼
Unified Navigation Response
```

## Workflow-Oriented Tutoring

Every learner request is transformed into an educational execution plan.

Example:

```
Explain Attention
        │
        ▼
Explanation Workflow
        │
        ▼
Example Workflow
        │
        ▼
Follow-up Workflow
        │
        ▼
Unified Learning Response
```

## Interactive Research Objects

Each research object exposes only the educational actions appropriate for its type.

Example:

```
Concept
    │
    ▼
Explain
Visualize
Compare
Quiz
Show Prerequisites
```

## Concept Actions

Selecting an action on a concept runs the real learning workflow behind it and returns the tutor's response, not just the workflow's name.

Example:

```
Attention
    │
    ▼
Explain
    │
    ▼
Explanation Workflow
    │
    ▼
Tutor Response
```

## Figure Actions

Diagrams and plots run the same real workflows too, so explaining a figure or exploring its related concepts returns an actual tutor response.

Example:

```
Figure 2
    │
    ▼
Explain
    │
    ▼
Explanation Workflow
    │
    ▼
Tutor Response
```

## Experiment Actions

Experimental evaluations run the same real workflows too, so comparing baselines or explaining results returns an actual tutor response.

Example:

```
Experiment 1
    │
    ▼
Compare
    │
    ▼
Comparison Workflow
    │
    ▼
Tutor Response
```

## Reference Actions

Cited papers run the same real workflows too, so exploring a reference's related work returns an actual tutor response instead of a bibliography entry.

Example:

```
Attention Is All You Need
    │
    ▼
Show Relations
    │
    ▼
Follow-up Workflow
    │
    ▼
Tutor Response
```

## Equation Actions

Mathematical expressions run the same real workflows as concepts, so explaining, visualizing, or implementing an equation returns an actual tutor response.

Example:

```
Equation (3)
    │
    ▼
Explain
    │
    ▼
Explanation Workflow
    │
    ▼
Tutor Response
```

## Personalized Object Actions

Recommended actions adapt to what a learner has already completed on an object, instead of showing the same static list to everyone.

Example:

```
Attention (first visit)
    │
    ▼
Explain, Visualize, Compare, Implement, Quiz

Attention (after completing Explain)
    │
    ▼
Visualize, Compare, Implement, Quiz
```

## Interaction History

Every educational interaction is recorded throughout the learning session, driving the personalized recommendations above.

Attention

↓

Explain

↓

Equation (3)

↓

Visualize

↓

Experiment 1

↓

Compare

↓

Interaction Timeline

## Interactive Object Pipeline

Every interaction follows one execution flow, regardless of object type.

```
Research Object
    │
    ▼
Dispatcher
    │
    ▼
Action Engine
    │
    ▼
Workflow
    │
    ▼
Interaction History
    │
    ▼
Action Recommendations
    │
    ▼
Unified Response
```

## Interaction Orchestration

Educational actions can be coordinated into structured learning experiences.

Attention

↓

Explain

↓

Visualize

↓

Quiz

↓

Complete Learning Session

## Interactive Research Engine

Every educational interaction flows through one high-level engine, whether it's a single action or a multi-action plan.

```
Research Object
    │
    ▼
Interactive Research Engine
    │
    ▼
Interaction Pipeline
    │
    ▼
Action Engine
    │
    ▼
Learning Workflow
    │
    ▼
Adaptive Tutor
```

## Platform Architecture

```
Research Paper
        │
        ▼
Analysis Layer
        │
        ▼
Knowledge Graph
        │
        ▼
Navigation Layer
        │
        ▼
Interaction Layer
        │
        ▼
Learning Workflows
        │
        ▼
Adaptive Tutor
```

Every subsystem is coordinated through the
`PreReqAIPlatform`.

## Command Line

`prerequisites analyze` runs the Prerequisite Explorer on a paper PDF -- the
same workflow as `POST /api/prerequisites/analyze` -- and prints a summary
(`--json` for the full result envelope).

```
python -m backend.cli prerequisites analyze <paper.pdf>
python -m backend.cli prerequisites analyze <paper.pdf> --json --diagnose
python -m backend.cli prerequisites analyze <paper.pdf> --max-seconds 60 --max-file-mb 20
```

Exits `0` on success; `1` when the analysis failed (including invalid
limits or a missing dependency); `2` on a usage error; `123` when a limit
(`--max-file-mb` or `--max-seconds`) was reached; `130` when cancelled (Ctrl-C).
Errors go to stderr as `error: ...` with a `hint:` line; `--json` prints the
result envelope to stdout instead. `python -m backend.cli --version` prints the version.

`recovery-decision evaluate` runs the recovery execution decision
lifecycle for a task end to end (authoritative decision, lineage
validation, impact/staleness detection, remediation/reconciliation,
final verification) and reports one consolidated result.

```
python -m backend.cli recovery-decision evaluate <task-id>
python -m backend.cli recovery-decision evaluate <task-id> --json
```

Exits `0` when the lifecycle completed with nothing left blocking;
non-zero (`1`) when it is blocked, failed, unresolved, or the
verification result is invalid; `2` on a usage error (missing/malformed
arguments).

`recovery-decision diagnose` is diagnostic-only: it reports the health
of a task's recovery execution decision lifecycle and each of its
dependencies (decision store, supersession resolver, impact analyzer,
staleness detector, remediation/reconciliation, lifecycle result
persistence, verification) without evaluating or changing anything.

```
python -m backend.cli recovery-decision diagnose <task-id>
python -m backend.cli recovery-decision diagnose <task-id> --json
```

Exits `0` only when overall status is `healthy`; non-zero (`1`) for
`degraded`, `blocked`, or `unavailable`; `2` on a usage error.

`recovery-decision readiness` is a deploy/CI gate: it composes
configuration validation, dependency diagnostics, and (if a task id is
given) that task's lifecycle health into one `ready`/`blocked` verdict.
Diagnostic-only -- it never evaluates or changes anything.

```
python -m backend.cli recovery-decision readiness
python -m backend.cli recovery-decision readiness <task-id>
python -m backend.cli recovery-decision readiness --json
```

Exits `0` only when `ready`; non-zero (`1`) when `blocked`; `2` on a
usage error.

## HTTP API

Start it with `uvicorn backend.main:app --port 8000`; interactive docs are at `/docs`.

| Request | Success | Failure |
| --- | --- | --- |
| `POST /api/prerequisites/analyze` (multipart field `paper`, a PDF, or instead `source`, an arXiv link or DOI; optional repeated `known` / `studied` names of at most 200 characters, `resume`) | `200`: `status`, `session_id`, `report`, `timings`, `warnings` | `400` unreadable or invalid PDF; `413` upload over 100 MB (`limit_exceeded`); `422` neither or both of `paper` and `source`, an invalid `source`, an oversized `known` / `studied` name, or a `resume` file that is not a saved plan |
| `GET /api/session/{session_id}` | `200`: `paper_title`, `active_concept`, `conversation_history`, ... | `404` unknown session |
| `POST /api/session/{session_id}/question` (JSON `{"question": "...", "topic": null, "mode": "intuition"}`) | `200`: `responses`, `recommendations`, ... | `404` unknown session; `422` empty question or a `topic` that is neither one of the paper's concepts nor a concept in its study plan (such as Probability) |
| `GET /api/session/{session_id}/quiz/question?concept=...`, `POST …/quiz/reveal` (`{"question_id"}`), `POST …/quiz/outcome` (`{"question_id", "outcome": "knew"\|"missed"}`), `GET …/quiz/progress` | Interactive quiz: a question without its answer (`question_id` such as `Softmax:1`; without `concept`, the paper concept needing most practice), its answer on reveal, one recorded outcome per served question (a repeat is `409`, an unknown id `404`, an unsupported concept or outcome `422`). Attempts are saved with the session; `GET /api/session/{session_id}` and the session report carry `quiz_progress` (per concept: attempts, knew, missed, mastery, status `needs_practice`/`progressing`/`mastered` after two `knew` in a row). The text quiz ("Quiz me on …") is unchanged. |

Workflow failures return the same envelope everywhere: `{"status": "failure", "stage": ..., "detail": ...,
"hint": ..., "warnings": [...]}`. Sessions are held in memory and end with the server process unless `PREREQAI_SESSION_DIR` is set (see above).

```bash
curl -s http://127.0.0.1:8000/api/session/<session_id>   # session_id comes from the analyze response
```

## API Generation

`python -m backend.cli api-generation` turns a validated API documentation
draft into a runnable FastAPI project. It has two commands: `generate`
(supports `--dry-run` and `--json`) and `check`.

See the walkthrough in `docs/api-generation-walkthrough.md` and the complete
example in `examples/api-generation/`.

## Deployment settings

Local use needs none of these. A server that other people can reach should set them (the full list is in `backend/api_auth.py`, `backend/security.py` and `backend/analysis_slots.py`):

- `PREREQAI_API_TOKEN` — every path under `/api/` then needs `Authorization: Bearer <token>`. A token that is only whitespace is a configuration error, not "no token".
- `PREREQAI_REQUIRE_AUTH=1` — authentication is mandatory: with no usable token every `/api/` request answers 503 instead of being served openly. `/health` reports `auth` as `enabled`, `disabled` or `misconfigured`.
- `PREREQAI_RATE_ANALYZE`, `PREREQAI_RATE_QUESTION`, `PREREQAI_RATE_IMPORT` — requests per `PREREQAI_RATE_WINDOW_SECONDS` (default 60) one client may start for analyses, tutor questions and profile imports; the next one answers 429 with `Retry-After`. Unset means unlimited. The count is shared by all worker processes, `/health` is never limited, and the client address is the connection's peer unless `PREREQAI_TRUSTED_PROXY=1` (then the last `X-Forwarded-For` entry).
- `/ready` answers 200 when the server can take work (writable slot and job folders, PyMuPDF, a usable authentication setting) and 503 with the failing checks otherwise; `/health` only says the process is up. `/metrics` serves Prometheus text (analyses by outcome and error category, request counts and latency by route template, authentication refusals, rate-limit refusals, slot and job gauges). Its counters are per process, so scrape every worker; it needs the bearer token when one is configured, and no series carries a learner, paper, session or address.
