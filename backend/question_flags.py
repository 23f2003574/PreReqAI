"""A learner's reports of practice questions that look wrong: a small, bounded, per-learner JSON file (`question_flags.json` in the profile directory, PREREQAI_PROFILE_DIR) that the human-review queue reads.
At most MAX_FLAGS questions are held per learner (a new report beyond that is refused), one report per question (a later one replaces it), a reason is at most MAX_REASON characters, and only questions of the
bank can be reported, so an unauthenticated flood or a made-up id cannot grow the file. A report is a request for a person to look at the question, never evidence that it is wrong."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from backend.filelock import locked, replace_file

FORMAT, MAX_FLAGS, MAX_REASON = "prereqai-question-flags", 200, 300
KINDS = ("wrong_answer", "ambiguous", "unclear", "other")


class FlagError(ValueError):
    pass


def store_path():
    from backend import principal

    directory = os.environ.get("PREREQAI_PROFILE_DIR", "").strip()
    return principal.namespaced(Path(directory)) / "question_flags.json" if directory else None


def load(path=None):
    path = path or store_path()
    if path is None or not Path(path).exists():
        return []
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [f for f in data.get("flags", []) if isinstance(f, dict)] if isinstance(data, dict) and data.get("format") == FORMAT else []


def flag(question_id, kind, reason=""):
    """Records the report and returns it. FlagError for an unknown question or kind, a reason that is too long, no store or a full one."""
    from backend.tutor.quiz_session import _lookup

    path = store_path()
    if path is None:
        raise FlagError("reports need a profile directory: set PREREQAI_PROFILE_DIR")
    try:
        concept, number, _item = _lookup(question_id)
    except Exception:
        raise FlagError(f"{question_id!r} is not a question of the bank") from None
    if kind not in KINDS:
        raise FlagError(f"kind must be one of {', '.join(KINDS)}")
    if not isinstance(reason, str) or len(reason) > MAX_REASON:
        raise FlagError(f"the reason is at most {MAX_REASON} characters")
    identifier = f"{concept}:{number}"
    with locked(path):
        flags = [f for f in load(path) if f.get("question_id") != identifier]
        if len(flags) >= MAX_FLAGS:
            raise FlagError(f"at most {MAX_FLAGS} questions can be reported; the review queue has them")
        entry = {"question_id": identifier, "concept": concept, "kind": kind, "reason": reason.strip(), "reported_on": datetime.now(timezone.utc).date().isoformat()}
        flags.append(entry)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        temporary = f"{path}.{os.getpid()}.tmp"
        Path(temporary).write_text(json.dumps({"format": FORMAT, "schema_version": 1, "flags": flags}, indent=1), encoding="utf-8")
        replace_file(temporary, path)
    return entry
