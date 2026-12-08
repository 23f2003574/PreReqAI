"""Misspecification stress test of the mastery estimate (backend/mastery_model.py) on SIMULATED learners whose true behaviour differs from what the model assumes.

The model declares guess and slip probabilities (mastery_model.guess_slip: about 0.25 guess on a four-option item, small slips). mastery_sim.py draws learners from the same assumptions, so it cannot show what happens when
they are wrong. Here every learner's TRUE guess probability is 0.25, 0.35 or 0.50 and its TRUE slip probability 0.05, 0.10 or 0.25 (SCENARIOS), and four kinds of learner answer six questions in rotation:
* knower: knows all six (ability 1): right with probability 1 - slip; reaching mastery is TRUE mastery;
* partial: knows k of the six, k = 1..5 drawn per learner (ability k/6): an item it knows is right with 1 - slip, one it does not with the true guess probability. Its true ability is known, so the 90% interval can be
  scored for coverage; declaring one with ability <= 4/6 mastered is a FALSE mastery;
* guesser: knows nothing (ability 0): right with the true guess probability; any mastery is FALSE;
* learner: guesses for the first LEARN_AT answers, then knows everything (within-session learning): it should be mastered by the end; reported as `learned_by_end` and `false_early` (declared mastered before it learned).
Measured per scenario and overall: the share of partial learners whose reported 90% interval contains their true ability after COVERAGE_AT answers, the false-mastery rate of guessers and low-ability partial learners, the true-mastery rate of
knowers, each with a 95% interval (backend/prereqai_eval/uncertainty.py). Everything is SYNTHETIC: it shows how the estimate behaves when its assumptions are wrong in these specific ways, not that it works for real learners. The gate
(python -m backend.prereqai_eval --gate) holds floors on the worst scenario, so a degradation of the estimate under misspecification fails."""
import random
from datetime import datetime, timedelta, timezone

from backend import mastery_model

from . import uncertainty

START = datetime(2026, 11, 1, 9, tzinfo=timezone.utc)
GUESS_VALUES, SLIP_VALUES = (0.25, 0.35, 0.50), (0.05, 0.10, 0.25)
SCENARIOS = [(g, s) for g in GUESS_VALUES for s in SLIP_VALUES]
QUESTIONS = tuple(f"q{n}" for n in range(1, 7))
DAYS, COVERAGE_AT, LEARN_AT, LEARNERS = 30, 24, 8, 100
KINDS = ("knower", "partial", "guesser", "learner")
SEED = 4242


def _scenario_seed(guess, slip, kind, index):
    return SEED + index * 1000 + round(guess * 100) * 7 + round(slip * 100) * 13 + KINDS.index(kind) * 100003


def run_learner(kind, guess, slip, index, days=DAYS):
    """{"kind", "ability" (final true ability), "mastered_at" (answers when first declared mastered, or None), "mastered_before_learning" (bool), "low", "high" (the reported interval after COVERAGE_AT answers)}."""
    rng = random.Random(_scenario_seed(guess, slip, kind, index))
    known = {"knower": set(QUESTIONS), "guesser": set(), "learner": set(), "partial": set(rng.sample(QUESTIONS, rng.randint(1, len(QUESTIONS) - 1)))}[kind]
    answers, times, mastered_at, early, interval = [], [], None, False, None
    for number in range(days):
        if kind == "learner" and number == LEARN_AT:
            known = set(QUESTIONS)
        question = QUESTIONS[number % len(QUESTIONS)]
        right = rng.random() < ((1 - slip) if question in known else guess)
        answers.append((right, "medium", question))
        times.append(START + timedelta(days=number))
        if mastered_at is None or number + 1 == COVERAGE_AT:
            result = mastery_model.estimate(answers, times)
            if mastered_at is None and result["mastered"]:
                mastered_at = number + 1
                early = kind == "learner" and number < LEARN_AT
            if number + 1 == COVERAGE_AT:
                interval = (result["low"], result["high"])
    return {"kind": kind, "ability": len(known) / len(QUESTIONS), "mastered_at": mastered_at, "early": early, "interval": interval}


def _rate(successes, n, group, metric):
    value = successes / n if n else 0.0
    spread = uncertainty.interval(value, n, group, metric)
    return {"value": round(value, 3), "n": n, "low": spread.get("low"), "high": spread.get("high")}


def evaluate(learners=LEARNERS, scenarios=None):
    """{"synthetic": True, "scenarios": {"guess=..,slip=..": {...rates...}}, "worst": {...}, "overall": {...}}: for each scenario the interval coverage of partial learners, the false-mastery rate of guessers and
    low-ability partial learners, the true-mastery rate of knowers and the share of learners that learned and were mastered by the end; `worst` takes each rate's worst scenario, `overall` pools them."""
    rows = {}
    for guess, slip in (scenarios or SCENARIOS):
        runs = {kind: [run_learner(kind, guess, slip, i) for i in range(learners)] for kind in KINDS}
        partial = runs["partial"]
        covered = sum(1 for r in partial if r["interval"] and r["interval"][0] <= r["ability"] <= r["interval"][1])
        low_ability = [r for r in partial if r["ability"] <= 4 / 6 + 1e-9]
        key = f"guess={guess},slip={slip}"
        rows[key] = {"guess": guess, "slip": slip,
                     "interval_coverage": _rate(covered, len(partial), key, "interval_coverage"),
                     "false_mastery_guesser": _rate(sum(r["mastered_at"] is not None for r in runs["guesser"]), learners, key, "false_mastery_guesser"),
                     "false_mastery_partial": _rate(sum(r["mastered_at"] is not None for r in low_ability), len(low_ability), key, "false_mastery_partial"),
                     "true_mastery_knower": _rate(sum(r["mastered_at"] is not None for r in runs["knower"]), learners, key, "true_mastery_knower"),
                     "false_early_learner": _rate(sum(r["early"] for r in runs["learner"]), learners, key, "false_early_learner"),
                     "learned_by_end": _rate(sum(r["mastered_at"] is not None for r in runs["learner"]), learners, key, "learned_by_end")}
    metrics = ("interval_coverage", "false_mastery_guesser", "false_mastery_partial", "true_mastery_knower", "false_early_learner", "learned_by_end")
    higher_is_better = {"interval_coverage", "true_mastery_knower", "learned_by_end"}
    worst = {m: (min if m in higher_is_better else max)(row[m]["value"] for row in rows.values()) for m in metrics}
    overall = {m: _rate(round(sum(row[m]["value"] * row[m]["n"] for row in rows.values())), sum(row[m]["n"] for row in rows.values()), "overall", m) for m in metrics}
    return {"synthetic": True, "validated_on_real_learners": False, "learners_per_cell": learners, "assumptions": {"model_guess": "about 0.25 on a four-option item (mastery_model.guess_slip)", "true_guess": list(GUESS_VALUES), "true_slip": list(SLIP_VALUES), "learn_at": LEARN_AT, "coverage_at": COVERAGE_AT},
            "note": "Synthetic stress test of the estimate under wrong guess/slip assumptions and within-session learning; not evidence about real learners.", "scenarios": rows, "worst": worst, "overall": overall}
