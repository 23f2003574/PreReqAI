# PreReqAI

Turns a research paper into a study plan. Give it a PDF, an arXiv link or a DOI and it finds the concepts the paper uses, works out what you need to know first, and lays out a day-by-day plan with links, a practice quiz and a tutor that answers only from the paper's own sentences.

**How it works:** PreReqAI is rule-based by default. Concepts come from a hand-written concept registry and prerequisites from a hand-written rule table, and no machine-learning model runs unless you turn on the optional Gemini tutor. [ARCHITECTURE.md](ARCHITECTURE.md) explains the design and its limits.

![The PreReqAI web page after analysing the bundled sample paper](docs/images/web-page.png)

## Quickstart

You need Python 3.10 or newer ([download](https://www.python.org/downloads/)) and [Git](https://git-scm.com/downloads). No API key or account is needed, and nothing after the install needs the internet unless you give it an arXiv link or a DOI.

**1. Download and install**

```bash
git clone https://github.com/23f2003574/PreReqAI.git
cd PreReqAI
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

The `activate` line depends on your shell:

- **fish:** `source .venv/bin/activate.fish`
- **Windows:** `.venv\Scripts\activate`
- If `python` is not found, use `python3` (Linux, macOS) or `py` (Windows) for the `venv` line.

**2. Try the bundled sample paper**

```bash
python -m backend.cli prerequisites analyze examples/prerequisites/sample-paper.pdf
```

You should see `Analysed 'Attention Is All You Need (PreReqAI sample paper)'` with concept and
prerequisite counts, and exit code 0. Add `--json` for the full report, or pass your own paper PDF.

**3. Open the web page**

```bash
python -m uvicorn backend.main:app --port 8000
```

Leave it running and open <http://127.0.0.1:8000/> in your browser. Choose a PDF or type an arXiv link, then press **Analyse paper**. Most papers take seconds; one with very dense plots can take a minute. Press Ctrl+C in the terminal to stop the server.

A short tour opens on your first visit. **Skip tour** (or finishing it) stops it opening again; **Take the tour** at the top of the page brings it back. The terminal commands have one too: `python -m backend.cli prerequisites tour`.

Next time, only the `cd`, `activate` and step 3 commands are needed.

**4. Keep your analyses (optional)**

By default, analyses are kept in memory and are lost when the server stops. To keep them, and what you already know, start the server with two folders set:

```bash
export PREREQAI_SESSION_DIR=~/prereqai-data/sessions
export PREREQAI_PROFILE_DIR=~/prereqai-data/profiles
python -m uvicorn backend.main:app --port 8000
```

- **fish:** `set -x PREREQAI_SESSION_DIR ~/prereqai-data/sessions`, and the same for `PREREQAI_PROFILE_DIR`
- **Windows (PowerShell):** `$env:PREREQAI_SESSION_DIR = "$HOME\prereqai-data\sessions"`, and the same for `PREREQAI_PROFILE_DIR`

The folders are created for you. On the page, type a name such as `me` under **Learner profile**, so it remembers what you know from one paper to the next.

<details>
<summary>If something goes wrong, or you want the HTTP API</summary>

- **`No module named fastapi` (or `backend`):** activate the environment again, and run the commands from the `PreReqAI` folder.
- **`address already in use`:** use another port, for example `--port 8001`, and open that address.
- **No concepts found:** the PDF may be a scan. Reading scans needs Tesseract; see [docs/usage.md](docs/usage.md).

With the server running, the same analysis from a second terminal:

```bash
curl -F "paper=@examples/prerequisites/sample-paper.pdf;type=application/pdf" \
    http://127.0.0.1:8000/api/prerequisites/analyze
```

</details>

## What it does

- **Prerequisite tree and study plan:** what each concept needs, in a safe order, with hours, readiness, deadlines and an `.ics` calendar.
- **Learner profile:** remembers what you know across papers; a spaced-review quiz tracks mastery.
- **Tutor:** answers questions with exact, page-cited quotations from the paper, and says so when the paper doesn't answer.
- **Claim checking:** a rule-based verifier checks every tutor claim against the passages it cites.
- **Curriculum:** plans several papers together, sharing their prerequisites.

## Documentation

- [docs/usage.md](docs/usage.md): the full guide (every CLI command, the HTTP API, the web page, limits, settings, security and tests).
- [ARCHITECTURE.md](ARCHITECTURE.md): how the pipeline fits together, and what is and isn't measured.
- [docs/settings.md](docs/settings.md), [docs/deployment.md](docs/deployment.md), [docs/session-format.md](docs/session-format.md), [docs/learner-profile-format.md](docs/learner-profile-format.md), [docs/release-checklist.md](docs/release-checklist.md).

Run the tests with `pip install -r requirements-dev.txt` and `python -m pytest backend/tests`.
