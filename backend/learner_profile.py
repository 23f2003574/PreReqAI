"""The optional persistent learner profile: the subjects a learner already knows or has studied, kept across papers.

A profile is a small versioned JSON file in the same envelope style as a saved session (see session/session_codec.py):

    {"format": "prereqai-learner-profile", "schema_version": 2, "known": ["Linear Algebra", ...], "studied": ["Probability", ...],
     "quiz": {"Softmax:1": {"concept": "Softmax", "attempts": 3, "knew": 2, "missed": 1, "streak": 1, "last_outcome": "knew",
                            "first_seen": "...Z", "last_seen": "...Z", "interval_hours": 12.0, "due": "...Z"}}}

Version 2 adds `quiz`: the learner's outcome history per question (see spaced_review.py for the review schedule). A version 1 file (no `quiz`) is read
as a version 2 profile with no quiz history, keeping its `known` and `studied`, and becomes version 2 the next time it is saved; the rewrite is checked
by reading it back before it replaces the file, so a faulty migration can never replace a valid profile.

It is separate from paper sessions, opt-in (the CLI's --profile FILE, the server's PREREQAI_PROFILE_DIR) and meant for the local, single-user
deployment: there are no accounts. Loading validates everything and never raises; a missing file is an empty profile, an unreadable one
(malformed, hostile, wrongly typed, from a newer version) is reported and left exactly as it is, never overwritten. Saving writes a temporary file,
syncs it and swaps it in, so an interrupted save keeps the previous profile.

Rules. Names are compared like everywhere else in PreReqAI (case, spaces, hyphens and underscores ignored) and stored once, in the spelling of
PreReqAI's own subjects; a name PreReqAI does not know is never added from a request, and one already in a file is kept untouched and not used
for anything. A subject is either known or studied: known wins. Explicit values given with a request add to the profile and never remove from
it; to forget a subject, edit the file. A profile subject that is not in a paper's study plan is simply not needed there (no warning)."""
from typing import Any
from datetime import datetime, timedelta, timezone
import json
import math
import os
import re
import threading

from backend.filelock import locked, replace_file
from pathlib import Path

FORMAT = "prereqai-learner-profile"
SCHEMA_VERSION = 3
MAX_QUESTIONS = 5000
_QUESTION_ID = re.compile(r"[^:\x00]{1,200}:\d{1,4}")
_COUNTS = ("attempts", "knew", "missed", "streak")
_HISTORY_CODE = re.compile(r"[01][lmh](@\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)?")
MAX_BYTES = 1024 * 1024
MAX_SUBJECTS = 2000
MAX_NAME_CHARS = 200
PROFILE_DIR_ENV = "PREREQAI_PROFILE_DIR"
_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")
_lock = threading.RLock()  # kept for callers that import it; the read-modify-write blocks use filelock.locked(path), which also queues other processes


class ProfileError(ValueError):
    """The file is not a usable profile; the message says why."""


class UnknownQuestion(ProfileError):
    """A review grade for a question the profile has never recorded: grading never creates an entry."""


class ProfileInputError(ProfileError):
    """A request to change a profile was invalid (an unknown concept, too many names); the profile is untouched."""


def key(name):
    return re.sub(r"[\s\-_]+", " ", str(name)).strip().casefold()


def vocabulary():
    """{comparison key: PreReqAI's spelling} of the subjects a learner can know: registry concepts and prerequisite subjects."""
    from backend.concepts import ConceptRegistry
    from backend.prerequisites.prerequisite_detector import PrerequisiteDetector

    names = {c.name for c in ConceptRegistry().all()} | {p for targets in PrerequisiteDetector.PREREQUISITE_RULES.values() for p in targets}
    return {key(name): name for name in sorted(names)}


def _dedupe(names, vocab=None):
    seen, result = set(), []
    for name in names:
        k = key(name)
        if k and k not in seen:
            seen.add(k)
            result.append((vocab or {}).get(k, str(name).strip()))
    return result


def parse(raw):
    """(known, studied) from the bytes of a profile file, or ProfileError saying why it cannot be used."""
    profile = parse_full(raw)
    return profile["known"], profile["studied"]


PAPER_ITEM_KINDS = ("cloze", "claim")  # the paper questions that are concept evidence (backend/tutor/paper_quiz.EVIDENCE_CLASS: equation and ordering answers are never recorded)
_PAPER_TEXT = {"prompt": 1200, "answer": 200, "quotation": 2000, "section": 300, "paper": 400}


def _paper_item(value):
    """The validated serving data of a paper question, {kind, prompt, answer, aliases, quotation, page_number, section, paper}, or None when it is not one."""
    if not isinstance(value, dict) or value.get("kind") not in PAPER_ITEM_KINDS:
        return None
    text = {name: value.get(name) for name in _PAPER_TEXT}
    if not all(isinstance(v := text[n], str) and v.strip() for n in ("prompt", "answer", "quotation")) or not all(v is None or (isinstance(v, str) and len(v) <= _PAPER_TEXT[n]) for n, v in text.items()):
        return None
    aliases, page = value.get("aliases", []), value.get("page_number")
    if not isinstance(aliases, list) or len(aliases) > 20 or not all(isinstance(a, str) and 0 < len(a) <= 200 for a in aliases) or not (page is None or (isinstance(page, int) and not isinstance(page, bool) and 0 < page <= 10**5)):
        return None
    return {"kind": value["kind"], **text, "aliases": list(aliases), "page_number": page}


def paper_item(question, paper_title=None):
    """The serving data stored with a recorded paper question (paper_quiz item) so review can serve and grade it without the paper; None for a kind that is not recorded."""
    if question.get("kind", "cloze") not in PAPER_ITEM_KINDS:
        return None
    return _paper_item({"kind": question.get("kind", "cloze"), "prompt": question["prompt"], "answer": question["answer"], "quotation": " ".join(str(question["quotation"]).split()),
                        "section": question.get("section"), "paper": (paper_title or None) and str(paper_title)[:_PAPER_TEXT["paper"]], "aliases": list(question.get("aliases") or [])[:20],
                        "page_number": question.get("page_number")})


def _quiz_entries(value):
    """The validated quiz history of a profile: {question_id: entry}; ProfileError for anything that is not one."""
    from backend import spaced_review

    if not isinstance(value, dict) or len(value) > MAX_QUESTIONS:
        raise ProfileError(f"'quiz' must be an object of at most {MAX_QUESTIONS} questions")
    result = {}
    for identifier, entry in value.items():
        if not (isinstance(identifier, str) and _QUESTION_ID.fullmatch(identifier) and isinstance(entry, dict)):
            raise ProfileError(f"'quiz' has an invalid question {str(identifier)[:40]!r}")
        counts = [entry.get(name) for name in _COUNTS]
        if (not all(isinstance(n, int) and not isinstance(n, bool) and 0 <= n <= 10**6 for n in counts) or entry["knew"] + entry["missed"] != entry["attempts"]
                or not isinstance(entry.get("concept"), str) or not entry["concept"].strip() or len(entry["concept"]) > MAX_NAME_CHARS
                or entry.get("last_outcome") not in ("knew", "missed") or any(spaced_review.parse_time(entry.get(f)) is None for f in ("first_seen", "last_seen", "due"))
                or isinstance(entry.get("interval_hours"), bool) or not isinstance(entry.get("interval_hours"), (int, float)) or not math.isfinite(entry["interval_hours"])):
            raise ProfileError(f"'quiz' has an invalid entry for {identifier!r}")
        graded = {name: entry[name] for name in spaced_review.GRADED_FIELDS if name in entry}  # optional: an entry saved before assessed answers existed has none (read as zero)
        if not all(isinstance(n, int) and not isinstance(n, bool) and 0 <= n <= 10**6 for n in graded.values()) or graded.get("graded_correct", 0) > graded.get("graded_attempts", 0):
            raise ProfileError(f"'quiz' has an invalid entry for {identifier!r}")
        if "graded_history" in entry:  # the last graded answers in order (spaced_review.HISTORY_LIMIT at most): "1h@<UTC time>" is correct with high confidence at that time, "0l" wrong with low confidence (schema 2: no time)
            history = entry["graded_history"]
            if (not isinstance(history, list) or len(history) > spaced_review.HISTORY_LIMIT or len(history) > graded.get("graded_attempts", 0)
                    or not all(isinstance(code, str) and _HISTORY_CODE.fullmatch(code) for code in history)):
                raise ProfileError(f"'quiz' has an invalid entry for {identifier!r}")
            graded = {**graded, "graded_history": list(history)}
        if "graded_first_at" in entry:  # when the first timed answer was given; it dates the answers that rolled out of graded_history (an optional field added in schema 3, so no version bump)
            if spaced_review.parse_time(entry["graded_first_at"]) is None:
                raise ProfileError(f"'quiz' has an invalid entry for {identifier!r}")
            graded = {**graded, "graded_first_at": entry["graded_first_at"]}
        if isinstance(entry.get("graded_interval_hours"), (int, float)) and not isinstance(entry.get("graded_interval_hours"), bool) and entry["graded_interval_hours"] > 0:  # the review interval of the last assessed answer (see spaced_review._graded_interval)
            graded = {**graded, "graded_interval_hours": entry["graded_interval_hours"]}
        if "confusions" in entry:  # {other concept: times its answer was picked for this question}, an optional field (no version bump)
            found = entry["confusions"]
            if (not isinstance(found, dict) or len(found) > spaced_review.MAX_CONFUSIONS
                    or not all(isinstance(k, str) and 0 < len(k) <= MAX_NAME_CHARS and isinstance(v, int) and not isinstance(v, bool) and 0 < v <= 10**6 for k, v in found.items())):
                raise ProfileError(f"'quiz' has an invalid entry for {identifier!r}")
            graded = {**graded, "confusions": dict(found)}
        if "choices" in entry:  # {answer code: times picked}, an optional field (no version bump); see spaced_review._choices
            found = entry["choices"]
            if (not isinstance(found, dict) or len(found) > spaced_review.MAX_CHOICES + 1
                    or not all(isinstance(k, str) and re.fullmatch(r"k|other|[0-9a-f]{8}", k) and isinstance(v, int) and not isinstance(v, bool) and 0 < v <= 10**6 for k, v in found.items())):
                raise ProfileError(f"'quiz' has an invalid entry for {identifier!r}")
            graded = {**graded, "choices": dict(found)}
        if "answer_formats" in entry:  # {format: assessed answers given in it}, an optional field (no version bump); see spaced_review._formats
            found = entry["answer_formats"]
            if (not isinstance(found, dict) or not found or not all(k in spaced_review.ANSWER_FORMATS and isinstance(v, int) and not isinstance(v, bool) and 0 < v <= 10**6 for k, v in found.items())
                    or sum(found.values()) > graded.get("graded_attempts", 0)):
                raise ProfileError(f"'quiz' has an invalid entry for {identifier!r}")
            graded = {**graded, "answer_formats": dict(found)}
        if "timed_answers" in entry or "timed_seconds" in entry:  # the response times of assessed answers: a count and a total of seconds
            pair: list[Any] = [entry.get("timed_answers"), entry.get("timed_seconds")]
            if not all(isinstance(n, int) and not isinstance(n, bool) and 0 <= n <= 10**8 for n in pair) or pair[1] > pair[0] * spaced_review.MAX_SECONDS or pair[0] > graded.get("graded_attempts", 0):
                raise ProfileError(f"'quiz' has an invalid entry for {identifier!r}")
            graded = {**graded, "timed_answers": pair[0], "timed_seconds": pair[1]}
        if "imported_at" in entry:  # when this question's assessed answers arrived through an import (see mark_imported): they were not collected by this installation, so a real research export leaves them out (an optional field, no version bump)
            if spaced_review.parse_time(entry["imported_at"]) is None:
                raise ProfileError(f"'quiz' has an invalid entry for {identifier!r}")
            graded = {**graded, "imported_at": entry["imported_at"]}
        if "ease" in entry or "last_grade" in entry:  # present only on entries reviewed with a grade (again, hard, good, easy)
            if (isinstance(entry.get("ease"), bool) or not isinstance(entry.get("ease"), (int, float)) or not 1.3 <= entry["ease"] <= 3.5 or entry.get("last_grade") not in spaced_review.GRADES):
                raise ProfileError(f"'quiz' has an invalid entry for {identifier!r}")
            graded = {**graded, "ease": entry["ease"], "last_grade": entry["last_grade"]}
        if "early_answers" in entry:  # successes given before the question was due, which moved neither streak nor schedule (spaced_review._early_answers); an optional field, no version bump
            early = entry["early_answers"]
            if isinstance(early, bool) or not isinstance(early, int) or not 0 < early <= entry["knew"]:
                raise ProfileError(f"'quiz' has an invalid entry for {identifier!r}")
            graded = {**graded, "early_answers": early}
        if "paper_item" in entry:  # what a paper question needs to be served again in review (see paper_item); an optional field, no version bump
            item = _paper_item(entry["paper_item"])
            if item is None:
                raise ProfileError(f"'quiz' has an invalid entry for {identifier!r}")
            graded = {**graded, "paper_item": item}
        result[identifier] = {**graded, "concept": entry["concept"].strip(), **{name: entry[name] for name in _COUNTS}, "last_outcome": entry["last_outcome"],
                              "first_seen": entry["first_seen"], "last_seen": entry["last_seen"], "interval_hours": entry["interval_hours"], "due": entry["due"]}
    return result


IMPORTED_PREFIXES = ("paper~", "claim~", "equation~", "order~")  # the question kinds a profile can hold besides the global concept questions ("Softmax:1")
FUTURE_SLACK = timedelta(minutes=10)  # clock skew allowed between the exporting and the importing machine


_PAPER_PREFIX_KIND = {"paper~": "cloze", "claim~": "claim"}  # the stored paper_item kind each recorded paper-question prefix holds (paper_quiz.build / _claims)


def _evidence_concepts():
    """{comparison key: (name, aliases)} of the concepts a paper question may be filed under: registry concepts and prerequisite subjects (vocabulary) and the learner's confirmed custom concepts."""
    from backend import custom_concepts
    from backend.concepts import ConceptRegistry

    found = {k: (name, ()) for k, name in vocabulary().items()}
    found.update({key(c.name): (c.name, tuple(c.aliases)) for c in ConceptRegistry().all()})
    found.update({key(c["name"]): (c["name"], tuple(c.get("aliases", ()))) for c in custom_concepts.load()[0]})
    return found


def _check_paper_entry(identifier, entry, refuse, known):
    """Refuse an imported paper, claim or ordering question filed under a concept this installation could not have recorded it for: an ordering item belongs to reading practice; a cloze or claim
    item to a registry, prerequisite-subject or confirmed custom concept; a stored paper_item must be of the kind its id says, and a cloze item's answer must name its concept (or an alias or
    initialism of it), because the blanked term IS the concept the answer is evidence about. Equation items stay accepted as they are: they are never mastery evidence (NON_CONCEPT_PREFIXES)."""
    from backend.tutor import paper_quiz

    if identifier.startswith("order~"):
        if entry["concept"] != paper_quiz.READING_PRACTICE:
            refuse(f"an ordering question belongs to {paper_quiz.READING_PRACTICE!r}, not {entry['concept']!r}")
        return
    prefix = next((p for p in _PAPER_PREFIX_KIND if identifier.startswith(p)), None)
    if prefix is None:
        return
    found = known.get(key(entry["concept"]))
    if found is None:
        refuse(f"{entry['concept']!r} is not a concept PreReqAI knows or a confirmed custom concept")
    item = entry.get("paper_item")
    if item is None:
        return
    if item["kind"] != _PAPER_PREFIX_KIND[prefix]:
        refuse(f"a {prefix} question holds a {_PAPER_PREFIX_KIND[prefix]} item, not a {item['kind']} item")
    if item["kind"] == "cloze":
        forms = {key(f) for f in paper_quiz.answer_forms(found[0], found[0], (*found[1], *item.get("aliases", ())))}
        answer = key(item["answer"])
        if answer not in forms and not any(re.search(rf"(?<![a-z0-9]){re.escape(form)}(?![a-z0-9])", answer) and "-" in str(item["answer"]) for form in forms if form):  # "GPT-4" names the concept its alias "GPT" belongs to: a hyphenated token is that term plus a version or a suffix (21 Dec 2026)
            refuse(f"its question's answer {item['answer']!r} does not name {found[0]!r}")


def validate_imported(quiz, moment=None):
    """Raise ProfileError naming the first entry of an imported quiz history that cannot be evidence this installation could hold: a concept question that does not exist or belongs to another
    concept, a question of an unsupported kind, a time in the future, a due date before the question was first seen, or a streak its answers cannot have produced. Loading a profile file from disk
    stays tolerant (parse_full); only evidence arriving through an import is held to this."""
    from backend import spaced_review
    from backend.tutor import quiz_session

    limit = (moment or spaced_review.now()) + FUTURE_SLACK
    known = _evidence_concepts() if any("~" in identifier for identifier in quiz) else {}
    for identifier, entry in quiz.items():
        def refuse(why):
            raise ProfileError(f"'quiz' entry {identifier!r} is not acceptable evidence: {why}")

        if "~" in identifier:
            if not identifier.startswith(IMPORTED_PREFIXES):
                refuse("its question format is not supported")
            _check_paper_entry(identifier, entry, refuse, known)
        else:
            try:
                concept, _number, _item = quiz_session._lookup(identifier)
            except quiz_session.QuizError:
                refuse("there is no such concept question")
            if concept.casefold() != entry["concept"].casefold():
                refuse(f"the question belongs to {concept!r}, not {entry['concept']!r}")
        first, last, due = (spaced_review.parse_time(entry[f]) for f in ("first_seen", "last_seen", "due"))
        stamps = [first, last, *(spaced_review.parse_time(entry.get(f)) for f in ("graded_first_at", "imported_at") if f in entry)]
        stamps += [spaced_review.parse_time(code.split("@", 1)[1]) for code in entry.get("graded_history", []) if "@" in code]
        if any(t is None or t > limit for t in stamps):
            refuse("it carries a time in the future")
        if last < first:
            refuse("it was last seen before it was first seen")
        if due < first:
            refuse("it is due before it was first seen")
        if not 0 < entry["interval_hours"] <= spaced_review.MAX_INTERVAL_DAYS * 24:
            refuse(f"its interval of {entry['interval_hours']} hours is outside what the schedule sets (at most {spaced_review.MAX_INTERVAL_DAYS} days)")
        held_after_miss = entry["last_outcome"] == "knew" and entry["streak"] == 0 and entry.get("early_answers", 0) >= 1 and entry["missed"] >= 1  # a success given early after a miss: recorded, schedule held (spaced_review._early)
        if (entry["streak"] > entry["knew"] or (entry["last_outcome"] == "missed" and entry["streak"]) or (entry["last_outcome"] == "knew" and not entry["streak"] and not held_after_miss)
                or (entry["attempts"] == 0 and entry["streak"])):
            refuse("its streak does not follow from its answers")


def parse_full(raw):
    """{"known": [...], "studied": [...], "quiz": {...}} from the bytes of a version 1, 2 or 3 profile file (older versions are read without loss and written as version 3), or ProfileError saying why it cannot be used."""
    try:
        data = json.loads(raw.decode("utf-8-sig"), parse_constant=lambda c: (_ for _ in ()).throw(ValueError(f"constant {c}")))
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise ProfileError(f"it is not valid JSON ({error})") from None
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ProfileError(f"it is not a PreReqAI learner profile (its format must be {FORMAT!r})")
    version = data.get("schema_version")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise ProfileError("its schema_version is missing or not a positive integer")
    if version > SCHEMA_VERSION:
        raise ProfileError(f"it was saved by a newer PreReqAI (profile version {version}; this one reads up to {SCHEMA_VERSION})")
    lists = []
    for field in ("known", "studied"):
        values = data.get(field, [])
        if (not isinstance(values, list) or len(values) > MAX_SUBJECTS
                or not all(isinstance(v, str) and 0 < len(v.strip()) <= MAX_NAME_CHARS and "\x00" not in v for v in values)):
            raise ProfileError(f"{field!r} must be a list of at most {MAX_SUBJECTS} non-empty names of at most {MAX_NAME_CHARS} characters")
        lists.append(values)
    vocab = vocabulary()
    known = _dedupe(lists[0], vocab)
    quiz = _quiz_entries(data["quiz"]) if version >= 2 and "quiz" in data else {}  # a version 1 file has no quiz history
    return {"known": known, "studied": [name for name in _dedupe(lists[1], vocab) if key(name) not in {key(k) for k in known}], "quiz": quiz}


_CACHE_LIMIT = 32
_cache: dict = {}  # resolved path -> (file signature, parsed profile)
_cache_lock = threading.Lock()
cache_stats = {"hits": 0, "parses": 0}


def _signature(target):
    info = target.stat()
    return (info.st_mtime_ns, info.st_size, info.st_ino)


def load_cached(path):
    """Like load_full, for read-only callers that ask again and again (every plan, calendar and curriculum request reads the session's profile): the parsed profile is kept while the file's modification
    time, size and inode are unchanged, so a save (which replaces the file) or any edit makes the next call parse it again. A file that is missing, unreadable or unusable is never cached. Each call gets
    its own copy, so a caller that changes it cannot change what the next one reads."""
    from copy import deepcopy

    target = Path(path)
    try:
        signature = _signature(target)
    except OSError:
        return load_full(target)
    name = str(target.resolve())
    with _cache_lock:
        held = _cache.get(name)
        if held is not None and held[0] == signature:
            cache_stats["hits"] += 1
            return deepcopy(held[1]), ""
    profile, problem = load_full(target)
    cache_stats["parses"] += 1
    if not problem:
        try:
            after = _signature(target)
        except OSError:
            return profile, problem
        if after == signature:  # the file did not change while it was being read
            with _cache_lock:
                if len(_cache) >= _CACHE_LIMIT:
                    _cache.pop(next(iter(_cache)))
                _cache[name] = (signature, deepcopy(profile))
    return profile, problem


def clear_cache():
    with _cache_lock:
        _cache.clear()


def load_full(path):
    """(profile, problem): the profile as {"known", "studied", "quiz"} and "" for a readable or missing file, else an empty profile and why it cannot be used."""
    target = Path(path)
    empty: dict[str, Any] = {"known": [], "studied": [], "quiz": {}}
    try:
        if not target.exists():
            return empty, ""
        if target.stat().st_size > MAX_BYTES:
            raise ProfileError(f"it is larger than {MAX_BYTES} bytes")
        return parse_full(target.read_bytes()), ""
    except ProfileError as error:
        return empty, f"the learner profile {target} was not used and was left unchanged: {error}"
    except OSError as error:
        return empty, f"the learner profile {target} could not be read ({getattr(error, 'strerror', None) or error}); it was left unchanged"


def load(path):
    """(known, studied, problem): problem is "" for a readable or missing file, else why the file cannot be used (then nothing is returned from it)."""
    target = Path(path)
    try:
        if not target.exists():
            return [], [], ""
        if target.stat().st_size > MAX_BYTES:
            raise ProfileError(f"it is larger than {MAX_BYTES} bytes")
        known, studied = parse(target.read_bytes())
        return known, studied, ""
    except ProfileError as error:
        return [], [], f"the learner profile {target} was not used and was left unchanged: {error}"
    except OSError as error:
        return [], [], f"the learner profile {target} could not be read ({getattr(error, 'strerror', None) or error}); it was left unchanged"


def mark_imported(quiz, moment):
    """`quiz` with every question that holds an assessed answer tagged `imported_at` (the UTC time of the import, or the earlier time an entry already carries, so a profile exported and imported again keeps
    its first import time). An imported document is a claim about answers given somewhere else: nothing shows they were collected under this installation's consent and assessment, so the research
    export (predictive.export_documents with provenance "real") leaves these questions out, whatever is answered on them later. An entry without assessed answers is returned unchanged."""
    from backend import spaced_review

    stamp = spaced_review.stamp(moment)
    return {identifier: ({**entry, "imported_at": entry.get("imported_at") or stamp} if entry.get("graded_attempts") else dict(entry)) for identifier, entry in quiz.items()}


MAX_REVEALS = 200  # recent answer reveals kept in a profile (the oldest go first); each matters only for review_servings.REVEAL_HOURS


def _reveals(value):
    """{question_id: UTC time} of a profile's recent reveals, keeping only well-formed entries (the field is advisory: a bad entry is dropped, never a reason to refuse the profile)."""
    from backend import spaced_review

    if not isinstance(value, dict):
        return {}
    kept = {k: v for k, v in value.items() if isinstance(k, str) and _QUESTION_ID.fullmatch(k) and spaced_review.parse_time(v) is not None}
    return dict(sorted(kept.items(), key=lambda pair: pair[1])[-MAX_REVEALS:])


def load_reveals(path):
    """{question_id: UTC time} of the answers this profile's learner was shown recently in any session (see record_reveal); {} for a missing or unusable file. Reveals are kept beside the quiz history,
    not in it, because a question can be revealed before it was ever answered."""
    target = Path(path)
    try:
        if not target.exists() or target.stat().st_size > MAX_BYTES:
            return {}
        data = json.loads(target.read_bytes().decode("utf-8-sig"))
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        return {}
    return _reveals(data.get("reveals")) if isinstance(data, dict) else {}


def record_reveal(path, question_id, moment=None):
    """Remember that the answer to `question_id` was shown to this profile's learner at `moment`, so a reply in another session or a review within review_servings.REVEAL_HOURS is checked but not
    recorded as evidence. Reveals older than that window are dropped on the way. ProfileError when the profile cannot be used (it is then left untouched)."""
    from backend import review_servings, spaced_review

    if not _QUESTION_ID.fullmatch(str(question_id)):
        raise ProfileError("a question id looks like 'Softmax:1'")
    moment = moment or spaced_review.now()
    with locked(path):
        profile, problem = load_full(path)
        if problem:
            raise ProfileError(problem)
        reveals = {k: v for k, v in load_reveals(path).items() if moment - spaced_review.parse_time(v) < timedelta(hours=review_servings.REVEAL_HOURS)}
        reveals[str(question_id)] = spaced_review.stamp(moment)
        save(path, profile["known"], profile["studied"], profile["quiz"], reveals=reveals)


def save(path, known, studied, quiz=None, reveals=None):
    """Write the profile atomically: the previous file stays intact if anything fails (the error is raised, the temporary file removed).
    `quiz` None keeps the quiz history the file already has, and `reveals` None the recent reveals it has; the text is read back and checked before it replaces the file."""
    target = Path(path)
    reveals = _reveals(load_reveals(target) if reveals is None else reveals)
    known = _dedupe(known)
    studied = [name for name in _dedupe(studied) if key(name) not in {key(k) for k in known}]
    if quiz is None:
        quiz, problem = load_full(target)
        if problem:
            raise ProfileError(problem)
        quiz = quiz["quiz"]
    text = json.dumps({"format": FORMAT, "schema_version": SCHEMA_VERSION, "known": known, "studied": studied, "quiz": quiz, **({"reveals": reveals} if reveals else {})}, indent=2) + "\n"
    written = parse_full(text.encode("utf-8"))  # a faulty rewrite raises here, before the previous file is touched
    if written["quiz"] != _quiz_entries(quiz):
        raise ProfileError("the quiz history did not survive being written; the profile was not changed")
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f".{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with locked(target):  # the swap itself is exclusive across processes too (a caller's read-modify-write block holds the same lock around it)
            with open(temp, "w", encoding="utf-8") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            _backup_older_version(target)
            replace_file(temp, target)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def _backup_older_version(target):
    """Before an older profile (schema 1 or 2) is first rewritten as schema 3, keep its bytes once as NAME.json.v<N>.bak; an existing backup is never replaced, and a file that cannot be read as an older
    profile is not copied. A backup that cannot be written stops the save (ProfileError), so the original is never replaced without its copy."""
    try:
        if not target.is_file():
            return
        raw = target.read_bytes()
        version = json.loads(raw.decode("utf-8-sig")).get("schema_version")
    except (OSError, ValueError, AttributeError):
        return
    if isinstance(version, bool) or not isinstance(version, int) or not 1 <= version < SCHEMA_VERSION:
        return
    backup = target.with_name(f"{target.name}.v{version}.bak")
    if backup.exists():
        return
    temp = backup.with_name(f".{backup.name}.{os.getpid()}.tmp")
    try:
        temp.write_bytes(raw)
        replace_file(temp, backup)
    except OSError as error:
        temp.unlink(missing_ok=True)
        raise ProfileError(f"the older profile could not be backed up ({getattr(error, 'strerror', None) or error}); it was left unchanged") from None


def backup_files(path):
    """The versioned backups of exactly this profile (NAME.json.v<N>.bak, see _backup_older_version), sorted; a profile whose name merely starts the same is never matched."""
    target = Path(path)
    pattern = re.compile(re.escape(target.name) + r"\.v\d+\.bak")
    try:
        return sorted(item for item in target.parent.iterdir() if pattern.fullmatch(item.name) and (item.is_file() or item.is_symlink()))
    except OSError:
        return []


def orphan_backups(directory):
    """Every versioned profile backup in the profiles directory, those whose profile is already gone included."""
    folder = Path(directory).expanduser()
    if not folder.is_dir():
        return []
    return sorted(item for item in folder.iterdir() if (match := re.fullmatch(r"(.+)\.json\.v\d+\.bak", item.name)) and _NAME.fullmatch(match.group(1)) and (item.is_file() or item.is_symlink()))


def remove_profile(path):
    """Delete a profile and all of its versioned backups for good; {"profile": bool, "backups": count} says what was removed. The backups go first: when one cannot be deleted the OSError is raised with the
    profile still there, so a deletion is never reported complete while a copy of the learner's data is left."""
    target, backups = Path(path), 0
    with locked(target):
        for item in backup_files(target):
            item.unlink(missing_ok=True)
            backups += 1
        existed = target.exists()
        target.unlink(missing_ok=True)
        clear_cache()
    return {"profile": existed, "backups": backups}


def record_quiz(path, question_id, concept, outcome, moment=None, graded=None, paper_item=None):
    """Remember one answered question in the profile (its history and next review time); returns the question's entry. ProfileError when the
    profile cannot be used (it is then left untouched) or the question or outcome is invalid; a concept PreReqAI does not know is refused."""
    from backend import spaced_review

    if outcome not in ("knew", "missed") or not _QUESTION_ID.fullmatch(str(question_id)):
        raise ProfileError("an outcome is 'knew' or 'missed' and a question id looks like 'Softmax:1'")
    name = vocabulary().get(key(concept))
    if name is None:
        raise ProfileError(f"{concept!r} is not a concept PreReqAI knows")
    with locked(path):
        profile, problem = load_full(path)
        if problem:
            raise ProfileError(problem)
        quiz = profile["quiz"]
        if question_id not in quiz and len(quiz) >= MAX_QUESTIONS:
            raise ProfileError(f"the profile already holds {MAX_QUESTIONS} questions")
        previous = quiz.get(question_id) or {}
        quiz[question_id] = spaced_review.update(quiz.get(question_id), name, outcome, moment or spaced_review.now(), graded)
        if paper_item or previous.get("paper_item"):  # a paper question keeps what review needs to serve it
            quiz[question_id]["paper_item"] = paper_item or previous["paper_item"]
        save(path, profile["known"], profile["studied"], quiz)
    return quiz[question_id]


def record_review(path, question_id, concept, grade, moment=None, difficulty="Medium", graded=None, existing_only=False):
    """Remember a review answered with a grade (again, hard, good, easy): the question's ease and next review time follow spaced_review.graded_update. Same errors as record_quiz.
    A recorded question keeps the concept its entry names: `concept` may be None, and a different one raises ProfileError (nothing is written). With `existing_only` (the review API) a
    question the profile does not hold raises UnknownQuestion instead of being created."""
    from backend import spaced_review

    if grade not in spaced_review.GRADES or not _QUESTION_ID.fullmatch(str(question_id)):
        raise ProfileError("a grade is again, hard, good or easy and a question id looks like 'Softmax:1'")
    name = vocabulary().get(key(concept)) if concept is not None else None
    if concept is not None and name is None:
        raise ProfileError(f"{concept!r} is not a concept PreReqAI knows")
    with locked(path):
        profile, problem = load_full(path)
        if problem:
            raise ProfileError(problem)
        quiz = profile["quiz"]
        stored = quiz.get(question_id)
        if stored is None and (existing_only or name is None):
            raise UnknownQuestion(f"The profile has no question {question_id!r}: only a question the learner answered can be graded.")
        if stored is not None:
            if name is not None and key(name) != key(stored["concept"]):
                raise ProfileError(f"question {question_id!r} is about {stored['concept']!r}, not {concept!r}: a review grade never changes a question's concept")
            name = stored["concept"]
        if question_id not in quiz and len(quiz) >= MAX_QUESTIONS:
            raise ProfileError(f"the profile already holds {MAX_QUESTIONS} questions")
        previous = quiz.get(question_id) or {}
        quiz[question_id] = spaced_review.graded_update(quiz.get(question_id), name, grade, moment or spaced_review.now(), difficulty, graded)
        if previous.get("paper_item"):
            quiz[question_id]["paper_item"] = previous["paper_item"]
        save(path, profile["known"], profile["studied"], quiz)
    return quiz[question_id]


REVIEW_MARGIN_DAYS = 1  # a concept is reviewed at least this many days before the forgetting model says it lapses (today, when it already has)
SPARSE_ANSWERS, SPARSE_FACTOR = 8, 0.6  # a concept rated mastered on fewer graded answers than this is reviewed after only this share of the time to its forecast lapse: little evidence, so a conservative date


def review_deadlines(quiz, queue_items, now, horizon_days=365):
    """({question_id: date} deadlines, {concept: forecast}) that make the question reviews and the forgetting forecast one plan: each concept the forecast says lapses (or has) is reviewed through ITS EARLIEST-DUE QUESTION, which must be placed
    by REVIEW_MARGIN_DAYS before the lapse (SPARSE_FACTOR of the way when the evidence is sparse). A concept whose own questions are all due before that needs no extra item: its question's due date stands."""
    from backend import mastery_model, spaced_review

    deadlines, carried = {}, {}
    for refresh in refresh_forecast(quiz, now, horizon_days):
        lapse = spaced_review.parse_time(refresh["due"])
        entries = [item for item in queue_items if item.get("concept") == refresh["concept"]]
        if lapse is None or not entries:
            continue
        evidence_at = mastery_model.last_evidence_time([e for e in quiz.values() if e.get("concept") == refresh["concept"]])
        sparse = sum(e.get("graded_attempts", 0) for e in quiz.values() if e.get("concept") == refresh["concept"]) < SPARSE_ANSWERS
        by = evidence_at + (lapse - evidence_at) * SPARSE_FACTOR if sparse and evidence_at is not None and lapse > evidence_at else lapse
        carrier = min(entries, key=lambda item: (item["due"], item["question_id"]))
        deadlines[carrier["question_id"]] = max(now.date(), (by - timedelta(days=REVIEW_MARGIN_DAYS)).date())
        carried[refresh["concept"]] = {**refresh, "scheduled_by": carrier["question_id"], "review_by": spaced_review.stamp(by)}
    return deadlines, carried


def review_ranks(concepts):
    """{concept: depth in the prerequisite graph} so that, on one day, the concepts others build on are reviewed first."""
    from backend.prerequisites.prerequisite_learning_planner import PrerequisiteLearningPlanner as Planner

    needs = Planner._needs()
    return {name: Planner._depth(name, needs) for name in concepts if name}


def cloze_ids(quiz):
    """The ids of the recorded fill-in-the-blank paper questions: for these the concept label is the answer (paper_quiz.answer_forms), so no listing of unanswered questions may carry it."""
    return {k for k, v in quiz.items() if k.startswith("paper~") and isinstance(v.get("paper_item"), dict) and v["paper_item"].get("kind", "cloze") == "cloze"} | {k for k, v in quiz.items() if k.startswith("paper~") and not v.get("paper_item")}


def conceal_cloze(quiz, *listings):
    """Hide the concept of every cloze question in the item lists given (in place): `concept` becomes None and `kind` says "cloze", so a listing can still say what is due without naming the answer."""
    hidden = cloze_ids(quiz)
    for listing in listings:
        for item in listing:
            if item.get("question_id") in hidden:
                item["concept"], item["kind"] = None, "cloze"
    return hidden


def review_schedule(path, today=None, cap=10, horizon_days=30):
    """(schedule, problem): the profile's due and upcoming reviews laid out over days under a daily cap (see spaced_review.schedule), as ONE plan with the forgetting forecast: a concept the model says lapses is reviewed, through its earliest-due question, before
    it does (see review_deadlines), the most urgent first, a concept others build on before the concepts that build on it. `refreshes` lists those concepts with the question and day that carry them."""
    from backend import spaced_review

    profile, problem = load_full(path)
    if problem:
        return {"days": [], "deferred": [], "cap": cap, "backlog_days": 0}, problem
    moment = spaced_review.now()
    queue = spaced_review.queue(profile["quiz"], moment, upcoming_limit=len(profile["quiz"]))
    items = [*queue["due"], *queue["upcoming"]]
    deadlines, carried = review_deadlines(profile["quiz"], items, moment)
    schedule = spaced_review.schedule(items, today or moment.date(), cap, horizon_days, deadlines, review_ranks({item.get("concept") for item in items}))
    placed = {item["question_id"]: day["date"] for day in schedule["days"] for item in day["items"]}
    refreshes = []
    for refresh in refresh_forecast(profile["quiz"], moment, horizon_days):  # the concept refreshes the forgetting model asks for: a lapsed concept is due now, a mastered one on the day it will lapse
        found = carried.get(refresh["concept"])
        refreshes.append({**refresh, **({"scheduled_by": found["scheduled_by"], "review_by": found["review_by"], "date": placed[found["scheduled_by"]]} if found and found["scheduled_by"] in placed else {})})
    schedule["refreshes"] = refreshes
    hidden = conceal_cloze(profile["quiz"], *(day["items"] for day in schedule["days"]), schedule["deferred"])
    for refresh in refreshes:  # a refresh names its concept; the question that carries it is not named beside it when that question is a cloze
        if refresh.get("scheduled_by") in hidden:
            refresh["scheduled_by"] = None
    return schedule, ""


def review_queue(path, moment=None, upcoming_limit=10):
    """(queue, problem): the due and upcoming reviews of a profile (see spaced_review.queue), or an empty queue and why the profile cannot be used."""
    from backend import spaced_review

    profile, problem = load_full(path)
    servable = {k: v for k, v in profile["quiz"].items() if reviewable(k, v)}
    queue = spaced_review.queue(servable, moment or spaced_review.now(), upcoming_limit)
    hidden = cloze_ids(profile["quiz"])
    queue["concepts"] = spaced_review.queue({k: v for k, v in servable.items() if k not in hidden}, moment or spaced_review.now(), upcoming_limit)["concepts"]
    conceal_cloze(profile["quiz"], queue["due"], queue["upcoming"])
    held = sorted(k for k in profile["quiz"] if k not in servable)
    if held:  # paper questions recorded before their serving data was kept: listed apart, never as due, since review cannot serve them
        queue["not_reviewable"] = [{"question_id": k, "concept": None if k in hidden else profile["quiz"][k]["concept"], "reason": "a question about a paper, saved before reviews could show it: practise it from that paper's questions"} for k in held]
    return queue, problem


def reviewable(question_id, entry):
    """Whether GET /api/review/question can serve the question: a bank question, or a paper question that carries its serving data."""
    if entry.get("paper_item"):
        return True
    from backend.tutor import quiz_session

    try:
        quiz_session._lookup(question_id)
    except quiz_session.QuizError:
        return False
    return True


NON_CONCEPT_PREFIXES = ("equation~", "order~")  # recognition (which subject an equation's notation belongs to) and reading practice (sentence order): not evidence about the concept they are filed under


def concept_evidence(quiz):
    """The entries of a profile's quiz history that are evidence about their concept: equation~ and order~ items (paper_quiz.EVIDENCE_CLASS) are left out, wherever they came from (recorded
    before 9e98c5e stopped new ones, or imported). They stay in the profile, its history and its export; only mastery, trajectories, confusions and the plans built on them ignore them."""
    return {k: v for k, v in (quiz or {}).items() if not str(k).startswith(NON_CONCEPT_PREFIXES)}


def mastery(quiz, now=None):
    """[{concept, questions, attempts, knew, missed, status, evidence, graded_attempts, graded_correct, high_confidence_wrong, last_seen}] per concept of a profile's quiz history, by name.
    Mastery needs ASSESSED evidence, answers the system checked itself (see backend/tutor/diagnostic.py); a self-reported "knew" never establishes it.
    status: "needs_practice" when any question was last missed; "mastered" when the uncertainty-aware estimate of backend/mastery_model.py says so (a high probability whose lower end is also high,
    from enough graded answers on at least two different questions; confident wrong answers weigh heavily); p_mastery, mastery_low, mastery_high and mastery_reason explain it; "needs_refresh" when it was mastered at its last graded answer but the forgetting model of backend/mastery_model.py (a probability that falls toward the prior by 10% of the remainder per review interval, a stated heuristic) puts it below REFRESH_P now; p_mastery is then the decayed probability, p_at_last_answer the earlier one, and `refresh_reason` says how far it fell; "self_reported" when the old self-graded rule (two questions, each "knew" with a
    streak of 2) holds but the assessed evidence does not; otherwise "progressing". evidence: "assessed" when the concept has any assessed answer, else "self_reported"."""
    from backend import spaced_review

    moment = now or spaced_review.now()
    quiz = concept_evidence(quiz)
    by_concept: dict[str, Any] = {}
    for question_id, entry in quiz.items():
        by_concept.setdefault(entry["concept"], []).append((question_id, entry))
    from backend import mastery_model as _mm

    rate = _mm.learner_retention(quiz.values())  # this learner's own forgetting rate (the default until enough of their reviews exist)
    result = []
    for concept in sorted(by_concept):
        identified, refresh_reason = by_concept[concept], None
        entries = [entry for _, entry in identified]
        graded = sum(e.get("graded_attempts", 0) for e in entries)
        confident_wrong = sum(e.get("high_confidence_wrong", 0) for e in entries)
        from backend import mastery_model

        estimate = mastery_model.estimate_entries(sorted(identified, key=lambda pair: (pair[1].get("first_seen", ""), pair[1].get("last_seen", ""))))  # with each question's own id: its difficulty and number of possible answers depend on it
        evidence_at = mastery_model.last_evidence_time(entries)
        if estimate is not None and evidence_at is not None:
            newest = max((e for e in entries if e.get("graded_attempts")), key=lambda e: (mastery_model.last_evidence_time([e]) or datetime.min.replace(tzinfo=timezone.utc), e.get("last_seen", "")))  # the entry of the newest ASSESSED answer
            estimate = mastery_model.apply_decay(estimate, (moment - evidence_at).total_seconds() / 86400, float(newest.get("graded_interval_hours", newest.get("interval_hours", 72.0))) / 24, rate["retention"])
        if any(e["last_outcome"] == "missed" for e in entries):
            status = "needs_practice"
        elif estimate is not None and estimate["mastered"]:
            status = "mastered"
        elif estimate is not None and estimate.get("lapsed"):
            status, refresh_reason = "needs_refresh", estimate["reason"]
        elif not graded and len(entries) >= 2 and all(e["streak"] >= 2 for e in entries):
            status = "self_reported"
        else:
            status = "progressing"
        result.append({"concept": concept, "questions": len(entries), "attempts": sum(e["attempts"] for e in entries), "knew": sum(e["knew"] for e in entries),
                       "missed": sum(e["missed"] for e in entries), "status": status, "evidence": "assessed" if graded else "self_reported", "graded_attempts": graded,
                       "graded_correct": sum(e.get("graded_correct", 0) for e in entries), "high_confidence_wrong": confident_wrong, "last_seen": max(e["last_seen"] for e in entries),
                       **({"p_mastery": estimate["p"], "p_knows": estimate["p_knows"], "mastery_quantity": "ability", "mastery_low": estimate["low"], "mastery_high": estimate["high"], "p_mastered_ability": estimate.get("p_mastered_ability", 1.0), "mastery_reason": estimate["reason"]} if estimate else {}),
                       **({"spaced_blocks": estimate["spaced_blocks"]} if estimate and "spaced_blocks" in estimate else {}),
                       **({"spacing_ready_at": estimate["spacing_ready_at"]} if estimate and "spacing_ready_at" in estimate else {}),
                       **({"p_at_last_answer": estimate["p_at_last_answer"], "retention": estimate["retention"], "days_since_evidence": estimate["days_since_evidence"]} if estimate and "p_at_last_answer" in estimate else {}),
                       **({"retention_rate": rate["retention"], "retention_status": rate["status"]} if estimate and "p_at_last_answer" in estimate else {}),
                       **({"refresh_reason": refresh_reason} if refresh_reason else {}),
                       **({"refresh_due_at": spaced_review.stamp(evidence_at + timedelta(days=mastery_model.days_until_lapse(estimate["p_at_last_answer"], estimate["interval_days"], rate["retention"])))}
                          if estimate and estimate.get("p_at_last_answer") is not None and (estimate["mastered"] or estimate.get("lapsed")) and evidence_at is not None else {})})
    return result


def refresh_forecast(quiz, now=None, horizon_days=30):
    """[{concept, due, lapsed, p_now, p_at_last_answer, days_overdue}] for the concepts whose assessed mastery the forgetting model (mastery_model.apply_decay) lets lapse: those that already have, and
    those that will within `horizon_days`, earliest first. `due` is the moment the decayed probability crosses the lapse threshold. A concept that was never rated mastered, or has no timed graded
    answer, has no forecast (too little evidence to say when it fades)."""
    from backend import spaced_review

    moment = now or spaced_review.now()
    found = []
    for item in mastery(quiz, moment):
        due = spaced_review.parse_time(item.get("refresh_due_at"))
        if due is None or item["status"] not in ("mastered", "needs_refresh") or due > moment + timedelta(days=horizon_days):
            continue
        found.append({"concept": item["concept"], "due": item["refresh_due_at"], "lapsed": item["status"] == "needs_refresh", "p_now": item.get("p_mastery"),
                      "p_at_last_answer": item.get("p_at_last_answer"), "days_overdue": round(max(0.0, (moment - due).total_seconds() / 86400), 1)})
    return sorted(found, key=lambda row: (row["due"], row["concept"]))


def describe_mastery(item):
    """One line about a mastery() item for the command line: status, counts, the estimate with its range (when there is one), why, and how long ago the last graded answer was; every estimate field is optional."""
    line = f"{item['concept']}: {item['status'].replace('_', ' ')} ({item['knew']} knew, {item['missed']} missed over {item['questions']} question(s))"
    if isinstance(item.get("p_mastery"), (int, float)):
        low, high = item.get("mastery_low", item["p_mastery"]), item.get("mastery_high", item["p_mastery"])
        line += f"; estimated ability {item['p_mastery']:.2f} (90% interval {low:.2f}-{high:.2f}; a heuristic, not a calibrated probability)"
    if isinstance(item.get("days_since_evidence"), (int, float)):
        line += f"; last graded answer {'today' if item['days_since_evidence'] < 1 else format(item['days_since_evidence'], '.0f') + ' day(s) ago'}"
    why = item.get("refresh_reason") or item.get("mastery_reason")
    return line + (f"\n    why: {why}" if why else "")


def mastered(quiz, now=None):
    """{concept: {questions, attempts, knew, last_seen}} for the concepts a profile's quiz history rates mastered (see mastery()): the evidence other papers' plans may offer as "you may
    already know this". A concept whose mastery has lapsed (status "needs_refresh") is not offered. It is only ever offered; nothing is removed from a plan because of it."""
    return {item["concept"]: {"questions": item["questions"], "attempts": item["attempts"], "knew": item["knew"], "last_seen": item["last_seen"]}
            for item in mastery(quiz, now) if item["status"] == "mastered"}


def _canonical(names, label, vocab, problems):
    kept = []
    for name in names:
        if not isinstance(name, str) or not 0 < len(name.strip()) <= MAX_NAME_CHARS:
            problems.append(f"{label}: {str(name)[:40]!r} is not a concept name")
        elif key(name) not in vocab:
            problems.append(f"{label}: {name.strip()!r} is not a concept PreReqAI knows")
        else:
            kept.append(vocab[key(name)])
    return kept


def update_profile(path, add_known=(), add_studied=(), forget=(), forget_quiz=()):
    """Change a profile atomically and return (profile, notes). `add_known` / `add_studied` add concepts (known wins over studied); `forget` removes concepts from both
    lists; `forget_quiz` removes the quiz history of concepts (a profile's mastery is otherwise never touched). A missing file starts an empty profile. ProfileInputError
    for any invalid name or too long a list (nothing is written); ProfileError for an unreadable profile (left as it is); OSError when it cannot be saved (the previous
    file is kept)."""
    lists = {"add_known": list(add_known), "add_studied": list(add_studied), "forget": list(forget), "forget_quiz": list(forget_quiz)}
    if any(len(names) > 200 for names in lists.values()):
        raise ProfileInputError("at most 200 concepts can be changed in one request")
    vocab = vocabulary()
    problems: list[Any] = []
    canonical = {label: _canonical(names, label, vocab, problems) for label, names in lists.items()}
    if problems:
        raise ProfileInputError("; ".join(problems))
    with locked(path):
        profile, problem = load_full(path)
        if problem:
            raise ProfileError(problem)
        known, studied, quiz, notes = profile["known"], profile["studied"], profile["quiz"], []
        gone = {key(name) for name in canonical["forget"]}
        known = [name for name in known if key(name) not in gone]
        studied = [name for name in studied if key(name) not in gone]
        known = _dedupe([*known, *canonical["add_known"]], vocab)
        for name in canonical["add_studied"]:
            if key(name) in {key(k) for k in known}:
                notes.append(f"{name} is already known, so it was not also marked studied")
        studied = [name for name in _dedupe([*studied, *canonical["add_studied"]], vocab) if key(name) not in {key(k) for k in known}]
        wiped = {key(name) for name in canonical["forget_quiz"]}
        quiz = {identifier: entry for identifier, entry in quiz.items() if key(entry["concept"]) not in wiped}
        save(path, known, studied, quiz)
    return {"known": known, "studied": studied, "quiz": quiz}, notes


def profile_names(directory):
    """The names of the profiles in the directory (files NAME.json with a valid name), sorted."""
    folder = Path(directory).expanduser()
    if not folder.is_dir():
        return []
    return sorted(item.stem for item in folder.glob("*.json") if _NAME.fullmatch(item.stem) and item.is_file())


def profile_path(directory, name=None):
    """The file of the named profile inside the configured directory ("default" when no name is given); None for an invalid name."""
    name = "default" if name in (None, "") else name
    return Path(directory).expanduser() / f"{name}.json" if _NAME.fullmatch(str(name)) else None


def configured_directory():
    value = os.environ.get(PROFILE_DIR_ENV, "").strip()
    if not value:
        return None
    from backend import principal

    return str(principal.namespaced(Path(value))) if principal.current() else value  # a named principal's profiles are in a folder of their own


class ProfileRun:
    """One analysis with a profile: `known` and `studied` are what to analyse with (the profile first, then the explicit values); `warnings`
    are about the profile; finish(outcome) saves the progress of a successful analysis and returns the outcome with the profile's notes."""

    def __init__(self, path, known, studied):
        self.path, self.vocab = Path(path), vocabulary()
        self.profile_known, self.profile_studied, problem = load(self.path)
        self.warnings = [problem] if problem else []
        self.readable = not problem
        self.explicit_known, self.explicit_studied = list(known), list(studied)
        self.known = _dedupe([*self.profile_known, *known])
        self.studied = [n for n in _dedupe([*self.profile_studied, *studied]) if key(n) not in {key(k) for k in self.known}]  # known wins
        self.save_known, self.save_studied = self._valid(self.explicit_known, "known"), self._valid(self.explicit_studied, "studied")

    def _valid(self, names, label):
        kept = []
        for name in _dedupe(n for value in names for n in str(value).split(",")):
            if key(name) in self.vocab:
                kept.append(self.vocab[key(name)])
            else:
                self.warnings.append(f"{label} {name!r} is not a subject PreReqAI knows, so it was not saved to the learner profile")
        return kept

    def _personalise(self, outcome):
        """Attach the personalised plan to the report and the session (only runs that use a profile have one; the paper's own analysis is unchanged)."""
        from backend.prerequisites.personalised_plan import build_plan
        from backend.session import session_manager

        session = session_manager.get(outcome.get("session_id") or "")
        if session is None:
            return
        plan = build_plan(session.paper, {"known": self.profile_known, "studied": self.profile_studied})
        outcome["report"]["personalised_plan"] = session.report["personalised_plan"] = plan
        session.profile = self.path.stem  # quiz outcomes of this session go to this profile
        session_manager.save(session)

    def finish(self, outcome):
        implicit = {key(n) for n in (*self.profile_known, *self.profile_studied)} - {key(n) for n in (*self.explicit_known, *self.explicit_studied)}
        if isinstance(outcome, dict):
            names = outcome.get("warnings") or []  # a profile subject that this paper's plan does not contain is not a problem
            kept = [w for w in names if not any(f" {n!r} is not in this paper's study plan" in w for n in (*self.profile_known, *self.profile_studied)
                                                if key(n) in implicit)]
            outcome["warnings"] = [*kept, *self.warnings]
        if not isinstance(outcome, dict) or outcome.get("status") != "success":
            return outcome
        if not self.readable:
            outcome["warnings"].append(f"the learner profile {self.path} was not updated, so this analysis's progress was not saved")
            return outcome
        done = [item["concept"] for item in outcome.get("report", {}).get("study_progress", []) if item.get("completed")]
        with locked(self.path):
            known, studied, problem = load(self.path)  # read again: another run may have saved since this one started
            if problem:
                outcome["warnings"].append(problem)
                return outcome
            known = _dedupe([*known, *self.save_known], self.vocab)
            studied = _dedupe([*studied, *self.save_studied, *done], self.vocab)
            try:
                save(self.path, known, studied)
            except OSError as error:
                outcome["warnings"].append(f"the learner profile {self.path} could not be saved ({getattr(error, 'strerror', None) or error}); "
                                           "the previous profile is unchanged")
                return outcome
        self._personalise(outcome)
        outcome["profile"] = {"path": str(self.path), "known": known, "studied": [n for n in studied if key(n) not in {key(k) for k in known}]}
        return outcome


RECURRING_CONFUSION = 2  # a pair is never a confusion on fewer wrong answers than this (one slip is not a misconception); it must also beat guessing, see backend/confusion_stats.py


def confusion_rows(wrong, picks):
    """Confusion rows from {concept: {question id: wrong answers}} and {(concept, other): {question id: picks of other}}: each pair with at least RECURRING_CONFUSION picks, tested against guessing
    (confusion_stats.assess), as {concept, confused_with, count, questions, expected, p_value, threshold, status}; recurring ones first, then by count."""
    from backend import confusion_stats

    rows = []
    for (concept, other), by_question in picks.items():
        if sum(by_question.values()) < RECURRING_CONFUSION:
            continue
        mine = wrong.get(concept, {})
        comparisons = len(confusion_stats.origins_of(mine) | {b for (a, b) in picks if a == concept})
        verdict = confusion_stats.assess(other, mine, by_question, comparisons)
        rows.append({"concept": concept, "confused_with": other, "questions": sorted(by_question), **verdict})
    return sorted(rows, key=lambda row: (row["status"] != "recurring", -row["count"], row["concept"], row["confused_with"]))


def confusion_pairs(quiz):
    """The concept pairs a learner may be mixing up, over a profile's quiz entries: for each pair (concept, confused_with), the wrong answers to `concept` questions that picked an option traced to
    `confused_with`, tested against what guessing among each question's wrong options would give (confusion_rows). `status` "recurring" is beyond guessing; "possible" is not. A wrong answer never
    changes a mastery estimate; this only reports the pattern."""
    wrong: dict[Any, Any] = {}
    picks: dict[Any, Any] = {}
    for identifier, entry in concept_evidence(quiz).items():
        concept = entry.get("concept")
        missed = max(0, int(entry.get("graded_attempts", 0) or 0) - int(entry.get("graded_correct", 0) or 0))
        if missed:
            wrong.setdefault(concept, {})[identifier] = missed
        for other, count in (entry.get("confusions") or {}).items():
            picks.setdefault((concept, other), {})[identifier] = count
    return confusion_rows(wrong, picks)


def mastery_graph_view(rows):
    """{concept: {p, p_direct, mastered, source, evidence, ...}} for the concepts of a profile's `mastery(...)` rows and the prerequisites they build on, with evidence along the prerequisite graph (backend/mastery_graph.py): a prerequisite
    of a mastered concept is shown as INFERRED (likely known, never mastered); a concept that needs a prerequisite the learner clearly lacks is shown CAPPED. A concept's own graded answers always win: `p_direct` is never changed. Only
    rows that the graph changes or adds are returned (a direct estimate the graph leaves alone is already in `mastery`)."""
    from backend import mastery_graph
    from backend.prerequisites.prerequisite_learning_planner import PrerequisiteLearningPlanner as Planner

    estimates: dict[str, Any] = {row["concept"]: {"p": row.get("p_knows", row["p_mastery"]), "mastered": row["status"] == "mastered", "answers": row.get("graded_attempts", 0)} for row in rows if row.get("p_mastery") is not None}
    needs_all = Planner._needs()
    needs = {name: sorted(Planner._closure(name, needs_all)) for name in estimates}
    for name in {need for found in needs.values() for need in found}:
        estimates.setdefault(name, None)
    view = mastery_graph.infer(estimates, needs)
    return {name: row for name, row in view.items() if row["source"] in ("inferred", "capped") or "inferred_support" in row or any(e["kind"] == "prerequisite_lacking" for e in row["evidence"])}


TRAJECTORY_MAX_POINTS = 60


def mastery_trajectory(quiz):
    """[{concept, quantity, points, answers, undated_answers, history}] per concept: the mastery estimate after each DATED assessed answer in time order (ties keep their stored order), so a learner can see the
    progression. Every point is computed from the answers up to it with the SAME estimate as `mastery` (ability mean, 90% interval, mastered rule), nothing is interpolated or invented: an answer with no recorded
    time is counted in `undated_answers` and not plotted. `history` says "none" (no assessed answer), "sparse" (fewer than 3 dated answers, no trend can be read) or "ok"; only the last TRAJECTORY_MAX_POINTS points
    are kept (the profile itself keeps the last 20 answers of each question)."""
    from backend import mastery_model as mm

    by_concept: dict[str, Any] = {}
    for question_id, entry in concept_evidence(quiz).items():
        by_concept.setdefault(entry["concept"], []).append((question_id, entry))
    rows = []
    for concept in sorted(by_concept):
        dated: list[Any] = []
        undated = 0
        for question_id, entry in by_concept[concept]:
            try:
                sequence, moments = mm.timed_sequence_from_counters(entry, question_id)
            except Exception:  # an entry this version cannot read adds nothing
                continue
            for index, answer in enumerate(sequence):
                when = moments[index] if index < len(moments) else None
                if when is None:
                    undated += 1
                else:
                    dated.append((when, len(dated), answer))
        dated.sort(key=lambda item: (item[0], item[1]))
        points = []
        for number in range(1, len(dated) + 1):
            window = dated[:number]
            estimate = mm.estimate([item[2] for item in window], [item[0] for item in window])
            if estimate is None:
                continue
            points.append({"time": window[-1][0].strftime("%Y-%m-%dT%H:%M:%SZ"), "answers": number, "correct": bool(window[-1][2][0]), "p": estimate["p"], "low": estimate["low"], "high": estimate["high"], "mastered": bool(estimate["mastered"])})
        total = len(dated) + undated
        if total:
            rows.append({"concept": concept, "quantity": "ability", "interval": 0.9, "answers": total, "undated_answers": undated, "history": "ok" if len(points) >= 3 else "sparse" if points else "none", "points": points[-TRAJECTORY_MAX_POINTS:]})
    return rows
