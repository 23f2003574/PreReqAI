# PreReqAI

Turns a research paper into a study plan. Give it a PDF, an arXiv link or a DOI and it finds the concepts the paper uses, works out what you need to know first, and lays out a day-by-day plan with links, a practice quiz and a tutor that answers only from the paper's own sentences.

**How it works:** PreReqAI is rule-based by default. Concepts come from a hand-written concept registry and prerequisites from a hand-written rule table, and no machine-learning model runs unless you turn on the optional Gemini tutor. [ARCHITECTURE.md](ARCHITECTURE.md) explains the design and its limits.

![The PreReqAI web page after analysing the bundled sample paper](docs/images/web-page.png)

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

The same workflow over HTTP, with a web page at `http://127.0.0.1:8000/`:

```bash
uvicorn backend.main:app --port 8000
curl -F "paper=@examples/prerequisites/sample-paper.pdf;type=application/pdf" \
    http://127.0.0.1:8000/api/prerequisites/analyze
```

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
