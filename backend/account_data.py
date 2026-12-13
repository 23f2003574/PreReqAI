"""A learner's own data: export it, erase it. Everything here is scoped to the principal of the request (backend/principal.py) and works on that principal's own storage only; no path, folder name or other learner's record
ever appears in a result. The export is bounded (EXPORT_MAX_BYTES of JSON: when a list would not fit, it is cut short and `truncated` names it); erasure is idempotent and reports counts only."""
import json
from pathlib import Path

from backend import analysis_cache, analysis_jobs, custom_concepts, learner_profile
from backend.session import session_manager

EXPORT_MAX_BYTES = 8 * 1024 * 1024
FORMAT = "prereqai-learner-export"
STORE_NAMES = ("custom_concepts", "question_flags")
STORE_NAME = "custom_concepts"  # custom_concepts.json lives in the profile folder and has a valid profile name, but it is the custom-concept store, not a profile


def _profile_names(directory):
    return [name for name in learner_profile.profile_names(directory) if name not in STORE_NAMES]


def _size(value):
    return len(json.dumps(value, default=str).encode("utf-8"))


def export_data():
    """{format, profiles: [{name, ...profile}], sessions: [summary], custom_concepts, consents (state, purpose, statement and dates per learner), truncated: [names of lists cut short]} for the current learner."""
    budget, truncated, out = EXPORT_MAX_BYTES, [], {"format": FORMAT, "schema_version": 1}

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
        profiles.append({"name": name, **profile, **({"problem": problem} if problem else {})})
    take("profiles", profiles)
    take("sessions", session_manager.summaries())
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
    """Deletes the current learner's sessions, profiles, custom concepts, jobs and cached analyses; {sessions, profiles, custom_concepts, jobs, cache_entries} counts removed (all 0 when there was nothing)."""
    counts = {"sessions": 0, "profiles": 0, "custom_concepts": 0, "jobs": 0, "cache_entries": 0}
    ids = set(session.session_id for session in session_manager.list())
    directory = session_manager._directory()
    if directory and Path(directory).is_dir():
        ids |= {path.stem for path in Path(directory).glob("*.session")}
    for session_id in ids:
        counts["sessions"] += bool(session_manager.delete(session_id))
    folder = learner_profile.configured_directory()
    if folder and Path(folder).is_dir():
        names = _profile_names(folder)
        counts["profiles"] = _unlink_all([Path(folder) / f"{name}.json" for name in names])
        _unlink_all([Path(folder) / f"{name}.json.bak" for name in names])
        from backend import learner_consent

        learner_consent.erase(folder)  # consent records are erased with the learner's data
        from backend import review_servings

        review_servings.erase(folder)  # open review servings too
    path = custom_concepts.store_path()
    if path is not None and path.is_file():
        counts["custom_concepts"] = _unlink_all([path])
    from backend import question_flags

    flags = question_flags.store_path()
    if flags:
        _unlink_all([flags])
    counts["jobs"] = analysis_jobs.jobs.erase_current()
    cache = analysis_cache.AnalysisCache.directory()
    if cache is not None and Path(cache).is_dir():
        counts["cache_entries"] = _unlink_all(list(Path(cache).glob("*.json")))
    analysis_cache.analysis_cache.clear()  # in-memory entries carry no owner; they are rebuilt on the next analysis
    return counts
