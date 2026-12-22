"""A learner's own data: export it, erase it. Everything here is scoped to the principal of the request (backend/principal.py) and works on that principal's own storage only; no path, folder name or other learner's record
ever appears in a result. The export is bounded (EXPORT_MAX_BYTES of JSON: when a list would not fit, it is cut short and `truncated` names it); erasure is idempotent and reports counts only."""
import json
from pathlib import Path

from backend import analysis_cache, analysis_jobs, custom_concepts, learner_profile
from backend.session import session_manager

EXPORT_MAX_BYTES = 8 * 1024 * 1024
FORMAT = "prereqai-learner-export"
SCHEMA_VERSION = 2  # 2: session_records (the answers and choices saved in each session), not only the session summaries
MAX_SESSION_ATTEMPTS = 5000  # the quiz attempts kept per session record; a session with more is cut short and says so (attempts_truncated)
STORE_NAMES = ("custom_concepts", "question_flags")
STORE_NAME = "custom_concepts"  # custom_concepts.json lives in the profile folder and has a valid profile name, but it is the custom-concept store, not a profile


def _profile_names(directory):
    return [name for name in learner_profile.profile_names(directory) if name not in STORE_NAMES]


def _size(value):
    return len(json.dumps(value, default=str).encode("utf-8"))


def _plain(value):
    """`value` as JSON data (anything JSON cannot hold becomes its text)."""
    return json.loads(json.dumps(value, default=str))


def session_record(session):
    """What a session holds about the learner, for the export: its quiz attempts as recorded (each answer with its question, what was picked, the outcome, whether it was graded, confidence, format and time), the subjects
    claimed known and the plan steps marked studied, the plan's start day, the adaptive-plan overrides and confirmation, and the suggestions the learner dismissed."""
    from backend import adaptive_plan
    from backend.study_plan_markdown import studied_concepts

    report = getattr(session, "report", None) or {}
    attempts = list(getattr(session, "quiz_attempts", None) or [])
    kept = [_plain(attempt) for attempt in attempts[:MAX_SESSION_ATTEMPTS] if isinstance(attempt, dict)]
    return {"session_id": session.session_id, "paper_title": getattr(session, "paper_title", ""), "created_at": getattr(session, "created_at", None), "profile": getattr(session, "profile", None),
            "plan_start": getattr(session, "plan_start", None), "quiz_attempts": kept, **({"attempts_truncated": len(attempts) - MAX_SESSION_ATTEMPTS} if len(attempts) > MAX_SESSION_ATTEMPTS else {}),
            "known": adaptive_plan.claimed_known(report), "studied": sorted(studied_concepts(report)),
            "adaptive_overrides": _plain(dict(report.get("adaptive_overrides") or {})), "adaptation_confirmed": report.get("adaptation_confirmed"),
            "dismissed_suggestions": _plain(list(getattr(session, "dismissed_suggestions", None) or []))}


def export_data():
    """{format, schema_version, profiles: [{name, ...profile}], sessions: [summary], session_records: [session_record], custom_concepts, question_flags, consents (state, purpose, statement and
    dates per learner), review_servings (open review questions per learner), truncated: [names of lists cut short]} for the current learner: everything erase_data removes."""
    budget, truncated, out = EXPORT_MAX_BYTES, [], {"format": FORMAT, "schema_version": SCHEMA_VERSION}

    def take(name, items):
        nonlocal budget
        kept = []
        for item in items:
            cost = _size(item)
            if cost > budget:
                truncated.append(name)
                break
            budget -= cost
            kept.append(item)
        out[name] = kept

    directory = learner_profile.configured_directory()
    profiles = []
    for name in _profile_names(directory) if directory else []:
        profile, problem = learner_profile.load_full(learner_profile.profile_path(directory, name))
        path = learner_profile.profile_path(directory, name)
        reveals = learner_profile.load_reveals(path)
        profiles.append({"name": name, **profile, **({"reveals": reveals} if reveals else {}), **({"problem": problem} if problem else {})})
    take("profiles", profiles)
    take("sessions", session_manager.summaries())
    take("session_records", [session_record(session) for session in session_manager.list()])
    concepts, _problem = custom_concepts.load()
    take("custom_concepts", concepts)
    from backend import question_flags

    take("question_flags", question_flags.load())
    from backend import learner_consent

    consents = []
    if directory:
        folder = learner_consent._folder(directory)
        names = sorted(path.stem for path in folder.glob("*.json")) if folder.is_dir() else []
        consents = [{"learner": name, **learner_consent.status(directory, name)} for name in names]
    take("consents", consents)
    from backend import review_servings

    servings = []
    if directory:
        folder = review_servings._folder(directory)
        for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
            open_servings = review_servings._read(path)
            if open_servings:
                servings.append({"learner": path.stem, "servings": [{"question_id": key, **value} for key, value in sorted(open_servings.items())]})
    take("review_servings", servings)  # erase_data removes these too, so the export shows them: which review questions are open, the options in the order shown and when (no answers)
    out["truncated"] = sorted(set(truncated))
    return out


def _unlink_all(paths):
    removed = 0
    for path in paths:
        try:
            path.unlink()
            removed += 1
        except OSError:
            continue
    return removed


def erase_data():
    """Deletes the current learner's sessions, profiles, consent records, open review servings, custom concepts, question flags, jobs and cached analyses; {sessions, profiles, profile_backups, consents,
    review_servings, custom_concepts, question_flags, jobs, cache_entries} counts the files removed (all 0 when there was nothing), so the learner is told about everything that went."""
    counts = {"sessions": 0, "profiles": 0, "profile_backups": 0, "consents": 0, "review_servings": 0, "custom_concepts": 0, "question_flags": 0, "jobs": 0, "cache_entries": 0}
    ids = set(session.session_id for session in session_manager.list())
    directory = session_manager._directory()
    if directory and Path(directory).is_dir():
        ids |= {path.stem for path in Path(directory).glob("*.session")}
    for session_id in ids:
        counts["sessions"] += bool(session_manager.delete(session_id))
    folder = learner_profile.configured_directory()
    if folder and Path(folder).is_dir():
        names = _profile_names(folder)
        for name in names:  # each profile with its own versioned backups, then the backups whose profile was already gone
            try:
                removed = learner_profile.remove_profile(learner_profile.profile_path(folder, name))
            except OSError:
                continue
            counts["profiles"] += removed["profile"]
            counts["profile_backups"] += removed["backups"]
        counts["profile_backups"] += _unlink_all(learner_profile.orphan_backups(folder))
        from backend import learner_consent

        counts["consents"] = learner_consent.erase(folder)  # consent records are erased with the learner's data
        from backend import review_servings

        counts["review_servings"] = review_servings.erase(folder)  # open review servings too
    path = custom_concepts.store_path()
    if path is not None and path.is_file():
        counts["custom_concepts"] = _unlink_all([path])
    from backend import question_flags

    flags = question_flags.store_path()
    if flags and Path(flags).is_file():
        counts["question_flags"] = _unlink_all([Path(flags)])
    counts["jobs"] = analysis_jobs.jobs.erase_current()
    cache = analysis_cache.AnalysisCache.directory()
    if cache is not None and Path(cache).is_dir():
        counts["cache_entries"] = _unlink_all(list(Path(cache).glob("*.json")))
    analysis_cache.analysis_cache.clear()  # in-memory entries carry no owner; they are rebuilt on the next analysis
    return counts
