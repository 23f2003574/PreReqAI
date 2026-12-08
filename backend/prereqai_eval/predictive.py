"""Predictive validation of the mastery model on chronologically held-out answers: `python -m backend.prereqai_eval --predictive [--log FILE ...] [--json]`.

A versioned, pseudonymous attempt log (`prereqai-attempt-log`, version 1) holds graded answers: {format, version, provenance, provenance_evidence, events: [{learner, concept, question_id, time, correct, confidence, answer_format}]}.
`evaluate` replays each learner's answers per concept in time order (answers of unknown time keep their file order, before timed ones). Before each answer it predicts P(correct) from the ability posterior
(backend/mastery_model.py `ability_posterior`) built ONLY from the earlier answers of that learner and concept, then scores the prediction and only then adds the answer: no future answer can reach an earlier prediction.
Scores: log-loss and Brier against two baselines (always 0.5; the running base rate of earlier answers), and a reliability table with a 95% Wilson interval per bin.
Provenance: a log is `real` only when it says so AND carries non-empty `provenance_evidence` AND reaches MIN_REAL_LEARNERS learners and MIN_REAL_ANSWERS scored answers; otherwise it is reported as synthetic or unknown and the report
says that nothing has been validated on real learners. With no log the evaluator runs on a SIMULATED log generated from known probabilities, which shows the harness recovers them, not that the model is right for people."""
from typing import Any
import hashlib
import json
import random
from datetime import datetime, timezone
from math import log, sqrt
from pathlib import Path

from backend import mastery_model as mm

FORMAT, VERSION = "prereqai-attempt-log", 1
MIN_REAL_LEARNERS, MIN_REAL_ANSWERS, BINS, WINDOW = 30, 300, 10, 40
EPS = 1e-6
_PROVENANCE = ("synthetic", "real", "unknown")


class LogError(ValueError):
    pass


def pseudonym(name, salt=""):
    return hashlib.sha256(f"{salt}|{name}".encode("utf-8")).hexdigest()[:12]


def export_profiles(paths, provenance="unknown", provenance_evidence="", salt=""):
    """An attempt log from exported learner profiles (docs/learner-profile-format.md); learner names become pseudonyms and no other personal field is copied."""
    events = []
    for number, path in enumerate(paths):
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            quiz = data.get("quiz", {})
        except (OSError, ValueError, AttributeError):
            continue
        learner = pseudonym(data.get("name") or f"profile-{number}", salt)
        for question_id, entry in (quiz.items() if isinstance(quiz, dict) else []):
            if not isinstance(entry, dict):
                continue
            try:
                sequence, moments = mm.timed_sequence_from_counters(entry, question_id)
            except Exception:  # an entry this version cannot read adds nothing
                continue
            for index, (ok, confidence, *_rest) in enumerate(sequence):
                when = moments[index] if index < len(moments) else None
                events.append({"learner": learner, "concept": entry.get("concept", question_id.split(":")[0]), "question_id": question_id, "time": when.isoformat() if when else None,
                               "correct": bool(ok), "confidence": confidence, "answer_format": "choice"})
    return {"format": FORMAT, "version": VERSION, "provenance": provenance, "provenance_evidence": provenance_evidence, "events": events}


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
            scored.append((learner, concept, ability * (1 - slip) + (1 - ability) * guess, event["correct"]))
            history.append((event["correct"], *mm.guess_slip(event.get("confidence", "medium"), mm.difficulty_of(event["question_id"]) or "Medium", space, event["correct"]), 1.0))
    return scored


def _scores(pairs):
    n = len(pairs)
    return {"answers": n, "log_loss": -sum(log(max(EPS, min(1 - EPS, p if ok else 1 - p))) for p, ok in pairs) / n, "brier": sum((p - ok) ** 2 for p, ok in pairs) / n}


def evaluate(log_):
    """The predictive report of an attempt log; LogError for a malformed one."""
    events = validate(log_)
    scored = predictions(events)
    pairs = [(p, ok) for _, _, p, ok in scored]
    learners = len({s[0] for s in scored})
    base, seen_ok, seen_n = [], 0, 0
    for _, ok in pairs:
        base.append((seen_ok / seen_n if seen_n else 0.5, ok))
        seen_ok, seen_n = seen_ok + ok, seen_n + 1
    bins = []
    for b in range(BINS):
        members = [(p, ok) for p, ok in pairs if min(BINS - 1, int(p * BINS)) == b]
        if members:
            k = sum(ok for _, ok in members)
            bins.append({"bin": f"{b / BINS:.1f}-{(b + 1) / BINS:.1f}", "answers": len(members), "mean_predicted": round(sum(p for p, _ in members) / len(members), 3), "observed": round(k / len(members), 3),
                         "observed_95_interval": [round(x, 3) for x in _wilson(k, len(members))]})
    sources = log_.get("sources")
    if not isinstance(sources, list) or not sources:
        sources = [{"provenance": log_.get("provenance"), "provenance_evidence": log_.get("provenance_evidence"), "learners": learners, "answers": len(pairs)}]
    kinds = []
    for source in sources:
        claimed_source = source.get("provenance") if source.get("provenance") in _PROVENANCE else "unknown"
        kinds.append("real" if claimed_source == "real" and str(source.get("provenance_evidence") or "").strip() else ("synthetic" if claimed_source == "synthetic" else "unknown"))
    by_provenance: dict[str, Any] = {}
    for source, kind in zip(sources, kinds):
        entry = by_provenance.setdefault(kind, {"sources": 0, "learners": 0, "answers": 0})
        entry["sources"] += 1
        entry["learners"] += int(source.get("learners", 0))
        entry["answers"] += int(source.get("answers", 0))
    claimed = kinds[0] if len(set(kinds)) == 1 else "mixed"
    # conservative: real only when EVERY contributing log is real with evidence, and the whole reaches the size floors
    real = set(kinds) == {"real"} and learners >= MIN_REAL_LEARNERS and len(pairs) >= MIN_REAL_ANSWERS
    label = "real" if real else (claimed if claimed in ("synthetic", "mixed") else "unknown")
    note = "Scores on real learners." if real else ("SIMULATED answers: this shows the harness works, not that the model predicts people." if label == "synthetic" else
                                                    f"Provenance is not validated real-learner data (claimed {claimed!r}; every input log needs real provenance evidence, and the whole needs {MIN_REAL_LEARNERS}+ learners and {MIN_REAL_ANSWERS}+ answers): nothing here validates the model on real learners.")
    return {"format": "prereqai-predictive-report", "version": VERSION, "provenance": label, "validated_on_real_learners": real, "note": note, "learners": learners, "by_provenance": by_provenance, "model": scored and _scores(pairs),
            "baseline_half": _scores([(0.5, ok) for _, ok in pairs]), "baseline_running_rate": _scores([(min(1 - EPS, max(EPS, p)), ok) for p, ok in base]), "reliability": bins}


def merge(logs):
    """One attempt log from several: learner ids are namespaced per source log (no cross-log collisions) and each source keeps its own provenance, evidence and counts in `sources`; `evaluate` calls the whole real only if every source is."""
    events, sources = [], []
    for number, item in enumerate(logs):
        found = validate(item)
        events += [{**e, "learner": f"{number}:{e['learner']}"} for e in found]
        sources.append({"provenance": item.get("provenance"), "provenance_evidence": item.get("provenance_evidence"), "learners": len({e["learner"] for e in found}), "answers": len(found)})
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
    lines += [f"  {r['bin']}: predicted {r['mean_predicted']:.2f}, observed {r['observed']:.2f} {r['observed_95_interval']} (n={r['answers']})" for r in report["reliability"]]
    return "\n".join(lines)
