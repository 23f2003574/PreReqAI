"""Hash lock for the held-out evaluation fixtures: a fixture that is meant to stay unseen cannot change silently.

fixtures/fixture_locks.json holds, per protected fixture, an append-only history of {sha256, frozen_on, justification}. The gate recomputes every hash: a fixture whose hash is not the latest entry, a history
that does not chain, a protected file nobody registered, or a registered file that is gone FAILS. The check is hard-wired into the gate (no threshold or setting turns it off). An intended replacement is
`python -m backend.prereqai_eval.fixture_lock --register fixtures/NAME.json --justification "why"`: it appends a dated entry that names the previous hash, so every change stays visible in the file's history
(and in git). Registering does not prove the fixture was not tuned against; it makes the change auditable."""

import argparse
import hashlib
import json
from datetime import date
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"
LOCKS = FIXTURES / "fixture_locks.json"
PROTECTED_MARKERS = ("heldout", "blinded", "holdout")  # a fixture whose file name has one of these is protected and must be registered
MIN_JUSTIFICATION = 20


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def protected_files(fixtures=FIXTURES):
    return sorted(p.name for p in Path(fixtures).glob("*.json") if any(m in p.name for m in PROTECTED_MARKERS) and p.name != LOCKS.name)


def load(locks=LOCKS):
    return json.loads(Path(locks).read_text(encoding="utf-8")) if Path(locks).exists() else {"format": "prereqai-fixture-locks", "fixtures": {}}


def check(fixtures=FIXTURES, locks=LOCKS):
    """The problems found, as a list of strings; empty when every protected fixture matches its latest registered hash."""
    data, problems = load(locks), []
    entries = data.get("fixtures", {})
    for name in protected_files(fixtures):
        if name not in entries:
            problems.append(f"{name}: protected fixture is not registered (python -m backend.prereqai_eval.fixture_lock --register)")
    for name, history in entries.items():
        path = Path(fixtures) / name
        if not history:
            problems.append(f"{name}: empty lock history")
            continue
        for before, after in zip(history, history[1:]):
            if after.get("previous_sha256") != before.get("sha256"):
                problems.append(f"{name}: lock history does not chain at {after.get('frozen_on')}")
        if not path.exists():
            problems.append(f"{name}: locked fixture is missing")
        elif digest(path) != history[-1]["sha256"]:
            problems.append(f"{name}: content changed since it was locked on {history[-1]['frozen_on']} (sha256 {digest(path)[:12]} != {history[-1]['sha256'][:12]}); register the change with a justification")
    return problems


def register(name, justification, fixtures=FIXTURES, locks=LOCKS, today=None):
    """Lock `name`'s current content. A first registration needs no previous hash; a replacement records it. ValueError for a short justification, a missing file or an unchanged fixture."""
    if len(str(justification or "").strip()) < MIN_JUSTIFICATION:
        raise ValueError(f"a justification of at least {MIN_JUSTIFICATION} characters is required")
    path = Path(fixtures) / name
    if not path.is_file():
        raise ValueError(f"{name}: no such fixture")
    data = load(locks)
    history = data.setdefault("fixtures", {}).setdefault(name, [])
    current = digest(path)
    if history and history[-1]["sha256"] == current:
        raise ValueError(f"{name}: unchanged since the last registration")
    entry = {"sha256": current, "frozen_on": (today or date.today()).isoformat(), "justification": str(justification).strip()}
    if history:
        entry["previous_sha256"] = history[-1]["sha256"]
    history.append(entry)
    Path(locks).write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return entry


def main(argv=None):
    parser = argparse.ArgumentParser(description="Register or verify the held-out fixture locks.")
    parser.add_argument("--register", help="fixture file name inside fixtures/ to lock")
    parser.add_argument("--justification", default="")
    args = parser.parse_args(argv)
    if args.register:
        try:
            print(json.dumps(register(args.register, args.justification), indent=1))
        except ValueError as error:
            print(f"refused: {error}")
            return 2
        return 0
    problems = check()
    print("\n".join(problems) or "all protected fixtures match their locks")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
