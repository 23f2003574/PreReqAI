"""Predictive validation of the mastery model on chronologically held-out answers: `python -m backend.prereqai_eval --predictive [--log FILE ...] [--json]`.

A versioned, pseudonymous attempt log (`prereqai-attempt-log`, version 1) holds graded answers: {format, version, provenance, provenance_evidence, events: [{learner, concept, question_id, time, correct, confidence, answer_format}]}.
`evaluate` replays each learner's answers per concept in time order (answers of unknown time keep their file order, before timed ones). Before each answer it predicts P(correct) from the ability posterior
(backend/mastery_model.py `ability_posterior`) built ONLY from the earlier answers of that learner and concept, then scores the prediction and only then adds the answer: no future answer can reach an earlier prediction.
Scores: log-loss and Brier against two baselines (always 0.5; the running base rate of earlier answers), and a reliability table with a 95% Wilson interval per bin. Reliability bins start as BINS equal-width
bins of the predicted probability; a bin with fewer than MIN_BIN_ANSWERS answers is merged with its neighbours, left to right, until it has enough (a short remainder joins the bin before it), and every
reported bin states the answers it rests on. The expected calibration error (ECE) is the answer-weighted mean of |mean predicted - observed| over those merged bins, with a 95% percentile interval from
BOOTSTRAP_RESAMPLES resamples of whole learners (their answers are not independent) under a fixed seed. Bins and the ECE are computed per provenance group: answers of real, synthetic and unknown sources are
never pooled into one bin.
Provenance: a log is `real` only when it says so AND carries non-empty `provenance_evidence` AND reaches MIN_REAL_LEARNERS learners and MIN_REAL_ANSWERS scored answers; otherwise it is reported as synthetic or unknown and the report
says that nothing has been validated on real learners. With no log the evaluator runs on a SIMULATED log generated from known probabilities, which shows the harness recovers them, not that the model is right for people."""
from typing import Any
import hashlib
import hmac
import json
import secrets
import random
from datetime import date, datetime, timezone
from math import log, sqrt
from pathlib import Path

from backend import mastery_model as mm

FORMAT, VERSION = "prereqai-attempt-log", 1
MIN_REAL_LEARNERS, MIN_REAL_ANSWERS, BINS, WINDOW = 30, 300, 10, 40
MIN_BIN_ANSWERS = 20  # a reliability bin rests on at least this many answers: a bin of 1-5 answers says nothing about calibration (its 95% interval spans most of 0-1)
BOOTSTRAP_RESAMPLES, BOOTSTRAP_SEED = 1000, 20261213  # the calibration-error interval: learners resampled with replacement, a fixed seed so the report is reproducible
EPS = 1e-6
_PROVENANCE = ("synthetic", "real", "unknown")
ANSWER_FORMATS = ("choice", "text", "self_graded", "mixed", "unknown")


class LogError(ValueError):
    pass


def new_salt():
    """A fresh random salt (128 bits) for one export."""
    return secrets.token_hex(16)


def pseudonym(name, salt):
    """A keyed pseudonym of `name`: HMAC-SHA256 under `salt`, 16 hex digits (64 bits). Without the salt the pseudonym cannot be recomputed from a guessed name (an unsalted hash of a name can); an empty salt is refused
    so no caller falls back to a predictable identity hash. This is PSEUDONYMISATION: whoever holds the salt and a candidate name can re-link them, and the answers themselves may identify a learner."""
    if not salt:
        raise LogError("a pseudonym needs a salt")
    return hmac.new(str(salt).encode("utf-8"), str(name).encode("utf-8"), hashlib.sha256).hexdigest()[:16]


KEY_ENV, KEY_FILE = "PREREQAI_EXPORT_KEY_DIR", "export-key"


def _key_directory():
    import os

    from backend import learner_profile

    configured = (os.environ.get(KEY_ENV) or "").strip()
    if configured:
        return Path(configured)
    profiles = learner_profile.configured_directory()
    return Path(profiles) if profiles else Path.home() / ".prereqai"


def installation_key():
    """The secret under which this installation pseudonymises learners: 256 random bits created once in a private (0600) file next to the profiles, so one learner keeps one pseudonym in every export. It is never
    written to an export; losing it only means later exports no longer match earlier ones, and anyone holding it and a candidate name can re-link them."""
    import os

    from backend.private_dir import private_dir

    directory = private_dir(_key_directory())
    path = directory / KEY_FILE
    if not path.exists():
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(secrets.token_hex(32))
        except FileExistsError:
            pass  # another process created it first
    key = path.read_text(encoding="utf-8").strip()
    if len(key) < 32:
        raise LogError("the export key file is damaged; remove it to start new pseudonyms")
    return key


def key_id(key):
    """A public identifier of a key (8 hex digits of an HMAC of a constant): exports made under one key carry it so a merge knows their pseudonyms name the same learners; it does not reveal the key."""
    return hmac.new(str(key).encode("utf-8"), b"prereqai-export-key-id", hashlib.sha256).hexdigest()[:8]


def consent_record(statement, recorded_on):
    """The consent a `real` log must carry: what the learners agreed to and the date it was recorded (YYYY-MM-DD). LogError for an empty statement or a date that is not one."""
    statement = str(statement or "").strip()
    try:
        date.fromisoformat(str(recorded_on or "").strip())
    except ValueError:
        raise LogError("consent needs the date it was recorded as YYYY-MM-DD") from None
    if len(statement) < 10:
        raise LogError("consent needs a statement of what the learners agreed to (at least 10 characters)")
    return {"statement": statement, "recorded_on": str(recorded_on).strip()}


def _consent_ok(consent):
    try:
        consent_record(consent.get("statement"), consent.get("recorded_on")) if isinstance(consent, dict) else consent_record("", "")
    except LogError:
        return False
    return True


PSEUDONYMISATION_NOTE = ("Learner names are replaced by keyed pseudonyms (HMAC-SHA256 under this installation's secret key, or a salt you chose; neither is stored in this file). This is pseudonymisation, not anonymisation: with the salt and a candidate name the "
                         "pseudonym can be recomputed, and the combination of concepts, questions and times may identify a person. Treat the file as personal data, keep the salt (if you chose one) apart from it, and do not publish it.")


def export_profiles(paths, provenance="unknown", provenance_evidence="", salt=None, consent=None):
    """An attempt log from exported learner profiles (docs/learner-profile-format.md); learner names become pseudonyms and no other personal field is copied.
    `salt` None draws a fresh random salt for this export (two exports of one profile then share no pseudonym and the salt is discarded unless the caller keeps it); an explicit salt gives reproducible pseudonyms.
    The `export` block records the schema, the generator and how the pseudonyms were made, never the salt. The answer format of an event is the one the profile recorded for its question: "choice", "text" or
    "self_graded" when one format was recorded, "mixed" when several were, "unknown" for a profile saved before formats were recorded (it is not assumed)."""
    documents = []
    for number, path in enumerate(paths):
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            data.get("quiz", {})
        except (OSError, ValueError, AttributeError):
            continue
        documents.append((data.get("name") or f"profile-{number}", data))
    return export_documents(documents, provenance, provenance_evidence, salt, consent)


def export_documents(documents, provenance="unknown", provenance_evidence="", salt=None, consent=None):
    """`export_profiles` for [(learner name, profile document)] already in memory (the API endpoint uses this: nothing is written to disk). A question tagged `imported_at` (its answers arrived through a profile
    import, see learner_profile.mark_imported) is left out of a "real" export, which may only hold answers collected under this installation's consent; `export.excluded_imported_questions` counts them. Any
    other provenance keeps them, with `origin` "imported" on each of their events."""
    if provenance == "real" and not _consent_ok(consent):
        raise LogError("provenance real needs a recorded consent (statement and date); a label and free-text evidence are not enough")
    chosen = salt if salt else installation_key()
    pseudonyms: dict[str, str] = {}
    events, excluded = [], 0
    for name, data in documents:
        quiz = data.get("quiz", {})
        learner = pseudonym(name, chosen)
        if pseudonyms.setdefault(learner, str(name)) != str(name):
            raise LogError("two learners received the same pseudonym; export them separately")
        for question_id, entry in (quiz.items() if isinstance(quiz, dict) else []):
            if not isinstance(entry, dict):
                continue
            imported = bool(entry.get("imported_at"))
            if imported and provenance == "real":
                excluded += 1
                continue
            try:
                sequence, moments = mm.timed_sequence_from_counters(entry, question_id)
            except Exception:  # an entry this version cannot read adds nothing
                continue
            formats = [k for k in (entry.get("answer_formats") or {}) if isinstance(k, str)]
            answer_format = formats[0] if len(formats) == 1 else "mixed" if formats else "unknown"
            for index, (ok, confidence, *_rest) in enumerate(sequence):
                when = moments[index] if index < len(moments) else None
                events.append({"learner": learner, "concept": entry.get("concept", question_id.split(":")[0]), "question_id": question_id, "time": when.isoformat() if when else None,
                               "correct": bool(ok), "confidence": confidence, "answer_format": answer_format, **({"origin": "imported"} if imported else {})})
    return {"format": FORMAT, "version": VERSION, "provenance": provenance, "provenance_evidence": provenance_evidence, **({"consent": consent_record(consent["statement"], consent["recorded_on"])} if provenance == "real" else {}), "events": events,
            "export": {**({"key_id": key_id(chosen)} if not salt else {}), "schema": f"{FORMAT}/{VERSION}", "generator": "prereqai export_profiles", "source": "learner profiles (prereqai-learner-profile)", **({"excluded_imported_questions": excluded} if provenance == "real" else {}),
                       "pseudonymisation": {"method": "hmac-sha256, 16 hex digits", "salt": "caller-supplied" if salt else "installation key (stable across exports)", "salt_stored": False, "anonymous": False, "note": PSEUDONYMISATION_NOTE}}}


def validate(log_):
    """The log's events, or LogError saying what is wrong (a malformed log never produces a score)."""
    if not isinstance(log_, dict) or log_.get("format") != FORMAT:
        raise LogError("not a prereqai-attempt-log")
    if log_.get("version") != VERSION:
        raise LogError(f"unsupported attempt-log version {log_.get('version')!r}")
    events = log_.get("events")
    if not isinstance(events, list) or not events:
        raise LogError("the log has no events")
    for number, event in enumerate(events):
        if not isinstance(event, dict) or not all(k in event for k in ("learner", "concept", "question_id", "correct")) or not isinstance(event["correct"], bool):
            raise LogError(f"event {number} is incomplete")
        if event.get("answer_format", "choice") not in ANSWER_FORMATS:
            raise LogError(f"event {number} has an unknown answer_format")
        if event.get("time") is not None:
            try:
                datetime.fromisoformat(str(event["time"]).replace("Z", "+00:00"))
            except ValueError:
                raise LogError(f"event {number} has an invalid time") from None
    return events


def _when(event):
    if event.get("time") is None:
        return None
    moment = datetime.fromisoformat(str(event["time"]).replace("Z", "+00:00"))
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 1.0)
    share, z2 = k / n, z * z
    centre, half = share + z2 / (2 * n), z * sqrt(share * (1 - share) / n + z2 / (4 * n * n))
    return (max(0.0, (centre - half) / (1 + z2 / n)), min(1.0, (centre + half) / (1 + z2 / n)))


def predictions(events):
    """[(learner, concept, predicted P(correct), correct)] in replay order; every prediction uses only the earlier answers of its own learner and concept."""
    return [row[:4] for row in _predictions(events)]


def _predictions(events):
    """predictions() with each row's source number (the `source` of a merged log's event, else 0) as a fifth item."""
    groups: dict[Any, Any] = {}
    for index, event in enumerate(events):
        groups.setdefault((event["learner"], event["concept"]), []).append((index, event))
    scored = []
    for (learner, concept), items in groups.items():
        items.sort(key=lambda pair: (pair[1].get("time") is not None, _when(pair[1]).timestamp() if pair[1].get("time") is not None else 0.0, pair[0]))
        history: list[Any] = []
        for _, event in items:
            space = mm.answer_space(event["question_id"])
            guess, slip = mm.guess_slip(event.get("confidence", "medium"), mm.difficulty_of(event["question_id"]) or "Medium", space)
            ability = mm.ability_posterior(history[-WINDOW:])["mean"]  # the earlier answers only
            scored.append((learner, concept, ability * (1 - slip) + (1 - ability) * guess, event["correct"], int(event.get("source", 0) or 0)))
            history.append((event["correct"], *mm.guess_slip(event.get("confidence", "medium"), mm.difficulty_of(event["question_id"]) or "Medium", space, event["correct"]), 1.0))
    return scored


def _scores(pairs):
    n = len(pairs)
    return {"answers": n, "log_loss": -sum(log(max(EPS, min(1 - EPS, p if ok else 1 - p))) for p, ok in pairs) / n, "brier": sum((p - ok) ** 2 for p, ok in pairs) / n}


def _merged_bins(pairs, bins, minimum):
    """[(first, last, members)]: equal-width bins of the predicted probability merged left to right until each holds `minimum` answers; a short remainder joins the bin before it. Empty bins at the start are skipped."""
    groups: list[Any] = []
    start: int | None = None
    members: list[Any] = []
    for b in range(bins):
        part = [(p, ok) for p, ok in pairs if min(bins - 1, int(p * bins)) == b]
        if part and start is None:
            start = b
        members = members + part
        if len(members) >= minimum:
            groups.append((start, b, members))
            start, members = None, []
    if members and groups:  # the remainder is too small: it joins the last full bin
        first, _, previous = groups.pop()
        groups.append((first, bins - 1, previous + members))
    return groups


def reliability_bins(pairs, bins=BINS, minimum=MIN_BIN_ANSWERS):
    """The reliability table of [(predicted, correct)] over the merged bins (see `_merged_bins`). Each bin: its range, `answers` (its effective sample size), mean predicted, observed share and a 95% Wilson interval.
    [] when all the answers together are fewer than `minimum`: no bin would mean anything."""
    if len(pairs) < minimum:
        return []
    table = []
    for first, last, items in _merged_bins(pairs, bins, minimum):
        k = sum(ok for _, ok in items)
        table.append({"bin": f"{first / bins:.1f}-{(last + 1) / bins:.1f}", "answers": len(items), "mean_predicted": round(sum(p for p, _ in items) / len(items), 3), "observed": round(k / len(items), 3),
                      "observed_95_interval": [round(x, 3) for x in _wilson(k, len(items))]})
    return table


def expected_calibration_error(pairs, bins=BINS, minimum=MIN_BIN_ANSWERS):
    """The answer-weighted mean of |mean predicted - observed| over the merged reliability bins (unrounded); None when there are too few answers for one bin."""
    if len(pairs) < minimum:
        return None
    total = len(pairs)
    return sum(len(items) / total * abs(sum(p for p, _ in items) / len(items) - sum(ok for _, ok in items) / len(items)) for _, _, items in _merged_bins(pairs, bins, minimum))


def calibration(rows, resamples=BOOTSTRAP_RESAMPLES, seed=BOOTSTRAP_SEED):
    """{"ece", "ece_95_interval", "answers", "learners", "min_bin_answers", "binning", "resamples", "seed"} for [(learner, concept, predicted, correct, ...)]. The interval resamples whole learners with replacement (a learner's
    answers are correlated); with fewer than two learners or too few answers it is None."""
    pairs = [(row[2], row[3]) for row in rows]
    by_learner: dict[Any, list[Any]] = {}
    for row in rows:
        by_learner.setdefault(row[0], []).append((row[2], row[3]))
    ece = expected_calibration_error(pairs)
    interval = None
    if ece is not None and len(by_learner) >= 2:
        rng, learners, values = random.Random(seed), sorted(by_learner, key=str), []
        for _ in range(resamples):
            sample = [pair for _ in learners for pair in by_learner[rng.choice(learners)]]
            value = expected_calibration_error(sample)
            if value is not None:
                values.append(value)
        values.sort()
        if values:
            interval = [round(values[int(0.025 * (len(values) - 1))], 4), round(values[int(0.975 * (len(values) - 1))], 4)]
    return {"ece": None if ece is None else round(ece, 4), "ece_95_interval": interval, "answers": len(pairs), "learners": len(by_learner), "min_bin_answers": MIN_BIN_ANSWERS,
            "binning": f"{BINS} equal-width bins of the predicted probability, merged left to right until each has {MIN_BIN_ANSWERS}+ answers; ECE weights each bin by its answers",
            "resamples": resamples if interval else 0, "seed": seed}


def evaluate(log_):
    """The predictive report of an attempt log; LogError for a malformed one."""
    events = validate(log_)
    rows = _predictions(events)
    scored = [row[:4] for row in rows]
    pairs = [(p, ok) for _, _, p, ok in scored]
    learners = len({s[0] for s in scored})
    base, seen_ok, seen_n = [], 0, 0
    for _, ok in pairs:
        base.append((seen_ok / seen_n if seen_n else 0.5, ok))
        seen_ok, seen_n = seen_ok + ok, seen_n + 1
    sources = log_.get("sources")
    if not isinstance(sources, list) or not sources:
        sources = [{"provenance": log_.get("provenance"), "provenance_evidence": log_.get("provenance_evidence"), "consent": log_.get("consent"), "learners": learners, "answers": len(pairs)}]
    kinds = []
    for source in sources:
        claimed_source = source.get("provenance") if source.get("provenance") in _PROVENANCE else "unknown"
        kinds.append("real" if claimed_source == "real" and str(source.get("provenance_evidence") or "").strip() and _consent_ok(source.get("consent")) else ("synthetic" if claimed_source == "synthetic" else "unknown"))
    by_provenance: dict[str, Any] = {}
    for source, kind in zip(sources, kinds):
        entry = by_provenance.setdefault(kind, {"sources": 0, "learners": 0, "answers": 0})
        entry["sources"] += 1
        entry["learners"] += int(source.get("learners", 0))
        entry["answers"] += int(source.get("answers", 0))
    kind_of = {number: kind for number, kind in enumerate(kinds)}
    by_kind: dict[str, list[Any]] = {}
    for row in rows:  # a source number a log does not list is of unknown provenance
        by_kind.setdefault(kind_of.get(row[4], "unknown"), []).append(row)
    calibration_by_provenance = {kind: {"reliability": reliability_bins([(r[2], r[3]) for r in group]), "calibration": calibration(group)} for kind, group in sorted(by_kind.items())}
    single = next(iter(calibration_by_provenance.values())) if len(calibration_by_provenance) == 1 else {"reliability": [], "calibration": None}  # mixed provenance: no pooled table
    claimed = kinds[0] if len(set(kinds)) == 1 else "mixed"
    # conservative: real only when EVERY contributing log is real with evidence, and the whole reaches the size floors
    real = set(kinds) == {"real"} and learners >= MIN_REAL_LEARNERS and len(pairs) >= MIN_REAL_ANSWERS
    label = "real" if real else (claimed if claimed in ("synthetic", "mixed") else "unknown")
    note = "Scores on real learners." if real else ("SIMULATED answers: this shows the harness works, not that the model predicts people." if label == "synthetic" else
                                                    f"Provenance is not validated real-learner data (claimed {claimed!r}; every input log needs real provenance evidence, and the whole needs {MIN_REAL_LEARNERS}+ learners and {MIN_REAL_ANSWERS}+ answers): nothing here validates the model on real learners.")
    return {"format": "prereqai-predictive-report", "version": VERSION, "provenance": label, "validated_on_real_learners": real, "note": note, "learners": learners, "by_provenance": by_provenance, "model": scored and _scores(pairs),
            "baseline_half": _scores([(0.5, ok) for _, ok in pairs]), "baseline_running_rate": _scores([(min(1 - EPS, max(EPS, p)), ok) for p, ok in base]), "reliability": single["reliability"], "calibration": single["calibration"],
            "by_provenance_calibration": calibration_by_provenance}


def merge(logs):
    """One attempt log from several. Logs exported under the same installation key (`export.key_id`) share their pseudonyms, so a learner who appears in two exports is ONE learner and an event present in both is kept once; logs without a
    key id (a chosen salt, older exports) are namespaced per source so unrelated learners never collide. Each source keeps its own provenance, consent, evidence and counts in `sources`; `evaluate` calls the whole real only if every source is."""
    events, sources, seen = [], [], set()
    for number, item in enumerate(logs):
        found = validate(item)
        shared = (item.get("export") or {}).get("key_id")
        prefix = f"key-{shared}" if shared else str(number)
        for e in found:
            event = {**e, "learner": f"{prefix}:{e['learner']}", "source": number}  # which source the answer came from: calibration is reported per provenance, never pooled
            identity = (event["learner"], event["question_id"], event.get("time"), event["correct"], event.get("confidence"))
            if shared and event.get("time") is not None and identity in seen:
                continue  # the same answer exported twice
            seen.add(identity)
            events.append(event)
        sources.append({"provenance": item.get("provenance"), "provenance_evidence": item.get("provenance_evidence"), "consent": item.get("consent"), "learners": len({e["learner"] for e in found}), "answers": len(found)})
    return {"format": FORMAT, "version": VERSION, "provenance": "mixed" if len({str(x["provenance"]) for x in sources}) > 1 else sources[0]["provenance"], "provenance_evidence": "", "sources": sources, "events": events}


def simulate(learners=40, answers=12, seed=11):
    """A SIMULATED attempt log: learners with a fixed true ability answer four-option questions (guess and slip as in the model) one a day."""
    rng, events = random.Random(seed), []
    for number in range(learners):
        theta = rng.random()
        for step in range(answers):
            guess, slip = mm.guess_slip("medium", "Medium", 4.0)
            events.append({"learner": f"sim{number}", "concept": "C", "question_id": f"sim:{step}", "time": f"2026-11-{1 + step % 28:02d}T09:00:00+00:00", "correct": rng.random() < theta * (1 - slip) + (1 - theta) * guess,
                           "confidence": "medium", "answer_format": "choice"})
    return {"format": FORMAT, "version": VERSION, "provenance": "synthetic", "provenance_evidence": "generated by predictive.simulate", "events": events}


def render(report):
    m, b = report["model"], report["baseline_half"]
    lines = [f"predictive validation: {report['provenance'].upper()} answers, {report['learners']} learners, {m['answers']} scored answers", report["note"],
             f"  model        log-loss {m['log_loss']:.3f}  Brier {m['brier']:.3f}", f"  always 0.5   log-loss {b['log_loss']:.3f}  Brier {b['brier']:.3f}",
             f"  running rate log-loss {report['baseline_running_rate']['log_loss']:.3f}  Brier {report['baseline_running_rate']['brier']:.3f}"]
    for kind, part in report.get("by_provenance_calibration", {}).items():
        c = part["calibration"]
        ece = "too few answers for a bin" if c["ece"] is None else f"ECE {c['ece']:.3f}" + (f" (95% interval {c['ece_95_interval'][0]:.3f}-{c['ece_95_interval'][1]:.3f}, {c['resamples']} learner resamples)" if c["ece_95_interval"] else " (no interval: fewer than two learners)")
        lines.append(f"  calibration on {kind.upper()} answers ({c['answers']} answers, {c['learners']} learners): {ece}; bins of {c['min_bin_answers']}+ answers")
        lines += [f"    {r['bin']}: predicted {r['mean_predicted']:.2f}, observed {r['observed']:.2f} {r['observed_95_interval']} (n={r['answers']})" for r in part["reliability"]]
    return "\n".join(lines)
