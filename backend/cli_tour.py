"""The first-time tour of the terminal commands: offered before `analyze` and `ask` in an interactive terminal until it is taken or skipped once, and shown at any time by `prerequisites tour`."""
import sys
from pathlib import Path

from backend.private_dir import private_dir

STEPS = (
    ("Analyse a paper", "Give a PDF, an arXiv link or a DOI:\n  python -m backend.cli prerequisites analyze paper.pdf"),
    ("Leave out what you know", "Add --known for each subject you already know:\n  ... analyze paper.pdf --known 'Linear Algebra' --known Probability"),
    ("Save your study plan", "Write a checklist you can tick, then carry on from it later:\n  ... analyze paper.pdf --plan-file plan.md\n  ... analyze paper.pdf --resume plan.md"),
    ("Plan to a deadline", "Get a day-by-day schedule:\n  ... analyze paper.pdf --deadline YYYY-MM-DD"),
    ("Ask about the paper", "Answers come from the paper and built-in definitions:\n  python -m backend.cli prerequisites ask paper.pdf 'What should I study first?'"),
    ("Use the web page", "It has everything above, plus quizzes:\n  python -m uvicorn backend.main:app --port 8000\n  then open http://127.0.0.1:8000/"),
)


def marker():
    return Path.home() / ".prereqai" / "tour-seen"


def _remember():
    try:
        private_dir(marker().parent)
        marker().touch()
    except (OSError, RuntimeError):
        pass  # nowhere to remember it: the tour is offered again next time


def _seen():
    try:
        return marker().exists()
    except (OSError, RuntimeError):
        return False


def _pressed_skip(prompt):
    print(prompt, end="", file=sys.stderr, flush=True)
    line = sys.stdin.readline()
    if not line:
        raise EOFError
    return line.strip().lower() in ("s", "skip")


def _interactive():
    return all(stream is not None and stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr))


def run_tour():
    """Every step, one key press apart in a terminal and all at once otherwise; "s" skips the rest."""
    pause = _interactive()
    for number, (title, text) in enumerate(STEPS, 1):
        print(f"\n{number} of {len(STEPS)}: {title}\n{text}", file=sys.stderr if pause else sys.stdout)
        if pause and number < len(STEPS) and _pressed_skip("Enter for the next step, s to skip: "):
            break
    if pause:
        print("\nSee it again with: python -m backend.cli prerequisites tour\n", file=sys.stderr)
    _remember()
    return 0


def offer_tour(as_json=False):
    """Offer the tour before a command, only when a person is at the terminal: scripts, pipes and --json are never asked."""
    if as_json or not _interactive() or _seen():
        return
    try:
        if _pressed_skip("New to PreReqAI? Press Enter for a one-minute tour, or type s to skip it: "):
            _remember()
        else:
            run_tour()
    except EOFError:
        print(file=sys.stderr)
