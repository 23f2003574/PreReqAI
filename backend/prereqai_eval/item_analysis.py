"""Item analysis of the practice bank from exported learner profiles: which questions are too easy or too hard, which do not separate stronger from weaker learners, which wrong options nobody picks and which keyed answers
strong learners seem to disagree with.

Input: exported profiles (`GET /api/profiles/<name>/export`, one learner each). Per question: p (the share of assessed answers that were right), the discrimination (the correlation, across learners, between a learner's share
right on the question and on all their other assessed answers), the wrong options of the question's own four that no learner picked, and, among the learners in the top third by the rest score, the wrong option picked more often
than the keyed one. That last finding is a CANDIDATE for human review (a possible miskey, or a misleading stem): it is never proof, and nothing here changes a question or the answer key.
What may be claimed: nothing about real learners unless there are at least calibration.MIN_REAL_LEARNERS profiles and MIN_REAL_ANSWERS assessed answers (the same minimum as the calibration report); below that the report is
computed and marked `descriptive_only`, with the reason. A question needs MIN_LEARNERS_PER_ITEM learners before it is judged."""
from typing import Any
import json
from math import sqrt
from pathlib import Path

MIN_LEARNERS_PER_ITEM = 8
TOO_EASY, TOO_HARD, LOW_DISCRIMINATION = 0.95, 0.15, 0.10


def load(paths):
    """[{question_id: entry}] one dict per readable profile with at least one assessed answer."""
    learners = []
    for path in paths:
        try:
            quiz = json.loads(Path(path).read_text(encoding="utf-8")).get("quiz", {})
        except (OSError, ValueError, AttributeError):
            continue
        kept = {q: e for q, e in (quiz.items() if isinstance(quiz, dict) else []) if isinstance(e, dict) and e.get("graded_attempts")}
        if kept:
            learners.append(kept)
    return learners


def _correlation(xs, ys):
    n = len(xs)
    if n < 3:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sx, sy = sqrt(sum((x - mx) ** 2 for x in xs)), sqrt(sum((y - my) ** 2 for y in ys))
    return None if sx == 0 or sy == 0 else round(sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (sx * sy), 3)


def _options(question_id):
    from backend.tutor import diagnostic

    try:
        return diagnostic.options_for(question_id), diagnostic.distractor_pool(question_id)[2]
    except Exception:
        return [], None


def analyse(learners):
    """{questions: [...per question...], flags: {...}, learners, answers, validity}. Questions are in id order."""
    from backend.tutor.diagnostic import choice_code
    from .calibration import MIN_REAL_ANSWERS, MIN_REAL_LEARNERS

    totals = []
    for quiz in learners:
        right = sum(e.get("graded_correct", 0) for e in quiz.values())
        count = sum(e.get("graded_attempts", 0) for e in quiz.values())
        totals.append((right, count))
    ids = sorted({q for quiz in learners for q in quiz})
    answers = sum(c for _, c in totals)
    rows = []
    flags: dict[str, list[Any]] = {"too_easy": [], "too_hard": [], "low_discrimination": [], "unchosen_options": [], "possible_miskey": []}
    rest_scores = []
    for index, quiz in enumerate(learners):
        right, count = totals[index]
        rest_scores.append(right / count if count else 0.0)
    cutoff = sorted(rest_scores, reverse=True)[max(1, len(rest_scores) // 3) - 1] if rest_scores else 1.0  # the top third by the share right overall (ties included)
    for qid in ids:
        takers = [(i, quiz[qid]) for i, quiz in enumerate(learners) if qid in quiz]
        attempts = sum(e["graded_attempts"] for _, e in takers)
        correct = sum(e.get("graded_correct", 0) for _, e in takers)
        row = {"question_id": qid, "learners": len(takers), "answers": attempts, "p": round(correct / attempts, 3) if attempts else None, "discrimination": None, "judged": len(takers) >= MIN_LEARNERS_PER_ITEM}
        if row["judged"]:
            own, rest = [], []
            for i, e in takers:
                r, c = totals[i][0] - e.get("graded_correct", 0), totals[i][1] - e["graded_attempts"]
                if c > 0:
                    own.append(e.get("graded_correct", 0) / e["graded_attempts"])
                    rest.append(r / c)
            row["discrimination"] = _correlation(own, rest)
            options, keyed = _options(qid)
            picked: dict[str, Any] = {}
            for _, e in takers:
                for code, n in (e.get("choices") or {}).items():
                    picked[code] = picked.get(code, 0) + n
            if options and picked:
                wrong = {choice_code(t, False): t for t in options if t != keyed}
                row["unchosen_options"] = sorted(code for code in wrong if code not in picked)
                top: dict[str, Any] = {}
                for i, e in takers:
                    if rest_scores[i] >= cutoff:
                        for code, n in (e.get("choices") or {}).items():
                            top[code] = top.get(code, 0) + n
                best = max((c for c in top if c not in ("k", "other")), key=lambda c: top[c], default=None)
                if best and top[best] > top.get("k", 0) and top[best] >= 3:
                    row["possible_miskey"] = {"option_code": best, "picked_by_top_third": top[best], "keyed_picked_by_top_third": top.get("k", 0)}
            if row["p"] >= TOO_EASY:
                flags["too_easy"].append(qid)
            if row["p"] <= TOO_HARD:
                flags["too_hard"].append(qid)
            if row["discrimination"] is not None and row["discrimination"] < LOW_DISCRIMINATION:
                flags["low_discrimination"].append(qid)
            if row.get("unchosen_options"):
                flags["unchosen_options"].append(qid)
            if row.get("possible_miskey"):
                flags["possible_miskey"].append(qid)
        rows.append(row)
    enough = len(learners) >= MIN_REAL_LEARNERS and answers >= MIN_REAL_ANSWERS
    reasons = [] if enough else [f"{len(learners)} learners and {answers} assessed answers are under the {MIN_REAL_LEARNERS} and {MIN_REAL_ANSWERS} needed to say anything about real learners"]
    return {"learners": len(learners), "answers": answers, "questions": rows, "flags": flags, "review_candidates": sorted(set(flags["possible_miskey"])),
            "validity": {"descriptive_only": not enough, "refused_because": reasons,
                         "note": "A flagged item is a candidate for human review, never proof that the key is wrong; nothing was changed."}}


def render(report):
    lines = [f"ITEM ANALYSIS: {report['learners']} learners, {report['answers']} assessed answers, {sum(q['judged'] for q in report['questions'])} questions with at least {MIN_LEARNERS_PER_ITEM} learners"]
    for name, ids in report["flags"].items():
        lines.append(f"  {name:<20}{len(ids):>4}  {', '.join(ids[:8])}{' ...' if len(ids) > 8 else ''}")
    lines.append("  review candidates (possible miskeys): " + (", ".join(report["review_candidates"]) or "none"))
    if report["validity"]["descriptive_only"]:
        lines.append("DESCRIPTIVE ONLY: " + "; ".join(report["validity"]["refused_because"]))
    lines.append(report["validity"]["note"])
    return "\n".join(lines)
