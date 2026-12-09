"""Learner-bound consent for using a learner's attempts as real data (research export).

A consent record lives in `consents/NAME.json` beside the learner's profiles (so a named token only reaches its own, see backend/principal.py) and names the learner it was given for, the purpose, the
statement the learner agreed to, when it was recorded, an optional expiry and, once withdrawn, when. A record is VALID only when its learner matches the profile asked for, the purpose is the export
purpose, it is not revoked and it has not expired. Withdrawing consent keeps an auditable history but excludes the learner from every later export; it cannot recall a file already downloaded. Erasing a
profile (or all of a learner's data) removes its consent record with it."""

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend.filelock import locked

PURPOSE = "attempt-log-export"
FORMAT = "prereqai-learner-consent"
MIN_STATEMENT = 10
MAX_DAYS = 3650


class ConsentError(ValueError):
    pass


def _folder(directory):
    return Path(directory).expanduser() / "consents"


def path_for(directory, learner):
    return _folder(directory) / f"{learner}.json"


def _now(now=None):
    return now or datetime.now(timezone.utc)


def _read(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("format") == FORMAT else None


def _write(path, record):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_suffix(".tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(record, handle, indent=1, sort_keys=True)
    os.replace(temporary, path)


def grant(directory, learner, statement, expires_days=None, now=None):
    """Record (or renew) the learner's consent. ConsentError for a short statement or an expiry outside 1..3650 days."""
    statement = str(statement or "").strip()
    if len(statement) < MIN_STATEMENT:
        raise ConsentError(f"the consent statement must say what the learner agreed to (at least {MIN_STATEMENT} characters)")
    if expires_days is not None and (isinstance(expires_days, bool) or not isinstance(expires_days, int) or not 1 <= expires_days <= MAX_DAYS):
        raise ConsentError(f"expires_days must be a whole number from 1 to {MAX_DAYS}")
    moment = _now(now)
    path = path_for(directory, learner)
    with locked(path):
        previous = _read(path) or {}
        history = list(previous.get("history", [])) + [{"event": "granted", "at": moment.isoformat()}]
        record = {"format": FORMAT, "learner": learner, "purpose": PURPOSE, "statement": statement, "granted_at": moment.isoformat(),
                  "expires_at": (moment + timedelta(days=expires_days)).isoformat() if expires_days else None, "revoked_at": None, "history": history}
        _write(path, record)
    return record


def revoke(directory, learner, now=None):
    """Withdraw consent. The record stays (marked revoked, with the history) so the withdrawal is auditable; False when the learner never gave consent."""
    path = path_for(directory, learner)
    with locked(path):
        record = _read(path)
        if not record:
            return False
        moment = _now(now).isoformat()
        if not record.get("revoked_at"):
            record["revoked_at"] = moment
            record["history"] = list(record.get("history", [])) + [{"event": "revoked", "at": moment}]
            _write(path, record)
    return True


def status(directory, learner, now=None):
    """({"state": none|granted|revoked|expired|invalid, ...}) for the learner; `valid` is true only for state granted."""
    record = _read(path_for(directory, learner))
    if record is None:
        return {"state": "none", "valid": False, "learner": learner}
    if record.get("learner") != learner or record.get("purpose") != PURPOSE:
        return {"state": "invalid", "valid": False, "learner": learner, "reason": "the record was not given by this learner for this purpose"}
    view = {"learner": learner, "purpose": PURPOSE, "statement": record.get("statement"), "granted_at": record.get("granted_at"), "expires_at": record.get("expires_at"), "revoked_at": record.get("revoked_at")}
    if record.get("revoked_at"):
        return {**view, "state": "revoked", "valid": False}
    if record.get("expires_at") and _now(now) >= datetime.fromisoformat(record["expires_at"]):
        return {**view, "state": "expired", "valid": False}
    return {**view, "state": "granted", "valid": True}


def erase(directory, learner=None):
    """Remove the consent record of one learner, or of all when `learner` is None; the number of files removed."""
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
