"""Open servings of spaced-review questions: one graded answer per serving.

GET /api/review/question opens a serving (the options in the order shown, when, an id) and POST /api/review/answer takes it: the answer is graded against those options and the serving is closed, so the
same serving can never be answered twice. Without an open serving an answer is refused (409) and the learner fetches the question again. A question answered again within REVEAL_HOURS of its last graded
answer (whose reply showed the right option) is checked and explained but NOT recorded: the learner has just seen the answer, so a right reply says little about knowing it.

The servings of a learner live in `review-servings/NAME.json` beside the profiles (owner-only file, written atomically under the profile lock family); they are not part of the profile, hold no answers,
expire after SERVING_HOURS and are erased with the profile or the learner's data."""

import json
import os
import secrets
from datetime import timedelta
from pathlib import Path

from backend.filelock import locked
from backend.mastery_model import SPACING_HOURS as REVEAL_HOURS  # the same window that makes answers one block of evidence in the mastery model

FORMAT = "prereqai-review-servings"
SERVING_HOURS = 24.0  # a serving older than this is not answerable: fetch the question again
MAX_OPEN = 200  # at most this many open servings per learner; the oldest go first


def _folder(directory):
    return Path(directory).expanduser() / "review-servings"


def path_for(directory, learner):
    return _folder(directory) / f"{learner}.json"


def _read(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    servings = data.get("servings") if isinstance(data, dict) and data.get("format") == FORMAT else None
    return {k: v for k, v in servings.items() if isinstance(k, str) and isinstance(v, dict)} if isinstance(servings, dict) else {}


def _write(path, servings):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_suffix(".tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump({"format": FORMAT, "servings": servings}, handle, indent=1, sort_keys=True)
    os.replace(temporary, path)


def _fresh(serving, moment):
    from backend import spaced_review

    served = spaced_review.parse_time(serving.get("served_at"))
    return served is not None and served <= moment + timedelta(minutes=5) and moment - served <= timedelta(hours=SERVING_HOURS)


def open_serving(directory, learner, question_id, options, moment):
    """Open a serving of `question_id` with `options` in the order shown and return its id. A newer serving of the same question replaces an open one (only the latest serving can be answered)."""
    from backend import spaced_review

    path = path_for(directory, learner)
    serving_id = secrets.token_hex(8)
    with locked(path):
        servings = {k: v for k, v in _read(path).items() if _fresh(v, moment)}
        servings[question_id] = {"id": serving_id, "served_at": spaced_review.stamp(moment), "options": list(options)}
        while len(servings) > MAX_OPEN:
            servings.pop(min(servings, key=lambda k: servings[k]["served_at"]))
        _write(path, servings)
    return serving_id


def take(directory, learner, question_id, serving_id, moment):
    """The open serving of `question_id` ({"id", "served_at", "options"}), closed by this call so no second answer can use it; None when there is none, it expired, or `serving_id` (when given) names another."""
    path = path_for(directory, learner)
    if not path.exists():
        return None
    with locked(path):
        servings = _read(path)
        serving = servings.get(question_id)
        if serving is None or not _fresh(serving, moment) or (serving_id is not None and serving.get("id") != serving_id) or not isinstance(serving.get("options"), list):
            return None
        del servings[question_id]
        _write(path, servings)
    return serving


def erase(directory, learner=None):
    """Remove the open servings of one learner, or of all when `learner` is None; the number of files removed."""
    folder = _folder(directory)
    targets = [path_for(directory, learner)] if learner else (sorted(folder.glob("*.json")) if folder.is_dir() else [])
    removed = 0
    for target in targets:
        try:
            target.unlink()
            removed += 1
        except OSError:
            continue
    return removed


def last_reveal(entry, revealed_at=None):
    """When the right option of this question was last shown to the learner: the time of its newest timed graded answer (every graded answer's reply shows it) or `revealed_at`, the time of an explicit
    reveal in any session the profile records (learner_profile.load_reveals), whichever is later; None when neither is known."""
    from backend import spaced_review
    from backend.mastery_model import decode_timed_history

    times = [t for _, _, t in decode_timed_history(entry.get("graded_history")) if t is not None]
    shown = spaced_review.parse_time(revealed_at) if revealed_at else None
    times += [shown] if shown is not None else []
    return max(times) if times else None


def revealed_recently(entry, moment, revealed_at=None):
    """True when the question's answer was shown less than REVEAL_HOURS before `moment` (by a graded reply, or by a reveal at `revealed_at`)."""
    shown = last_reveal(entry or {}, revealed_at)
    return shown is not None and moment - shown < timedelta(hours=REVEAL_HOURS)


def response_seconds(serving, moment):
    """Seconds from the serving's authoritative `served_at` to `moment` (the answer), or None when the serving carries no readable time (a legacy serving): such an answer is never a rapid guess."""
    from backend import spaced_review

    served = spaced_review.parse_time((serving or {}).get("served_at"))
    return None if served is None else max((moment - served).total_seconds(), 0.0)
