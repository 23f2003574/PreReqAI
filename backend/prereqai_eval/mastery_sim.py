"""A deterministic simulation of learners answering the diagnostic, to measure what the mastery estimate (backend/mastery_model.py) does with evidence it should and should not accept.

Four kinds of simulated learner answer four-option questions (confidence "medium"), one answer a day over `days` days, drawing from a concept's questions in rotation (a concept has two or three):
* guesser: picks at random, so is right a quarter of the time. Declaring it mastered at any point is a FALSE MASTERY;
* partial: knows part of the concept and is right 60 percent of the time. Mastery at any point is also false;
* knower: right 95 percent of the time (a slip is possible). Reaching mastery within the days is TRUE MASTERY, and the median number of answers it took is reported;
* crammer: a knower who answers all of its questions in one sitting (a few minutes apart). Mastery from one sitting is a false durable mastery.
Every learner draws from random.Random(seed + index), so the numbers are reproducible. This measures the DESIGN of the estimate on simulated learners; it is not evidence about real learners, and the
simulated answer probabilities are assumptions, not data. The gate (python -m backend.prereqai_eval --gate) holds ceilings on the false rates and a floor on the true rate."""
import random
from datetime import datetime, timedelta, timezone
from statistics import median

from backend import mastery_model

START = datetime(2026, 11, 1, 9, tzinfo=timezone.utc)
KINDS = {"guesser": 0.25, "partial": 0.60, "knower": 0.95, "crammer": 0.95}
HIGH_CONFIDENCE_GUESSER = 0.25  # a guesser who states "high" confidence on every answer: stated confidence must not buy mastery
# Mixed-difficulty variant: six questions (two Easy, two Medium, two Hard) and, per kind, the chance of a right answer to each level. These are the SIMULATOR's own numbers, deliberately not the guess and slip factors of
# mastery_model (a guesser is right a quarter of the time whatever the level; a knower misses a Hard question more often than the model's slip factors assume), so the estimator is not scored on the world it assumes.
MIXED_QUESTIONS = {"e1": "Easy", "e2": "Easy", "m1": "Medium", "m2": "Medium", "h1": "Hard", "h2": "Hard"}
MIXED_ORDER = ("e1", "m1", "h1", "e2", "m2", "h2")
MIXED_ACCURACY = {"guesser": {"Easy": 0.30, "Medium": 0.25, "Hard": 0.20}, "partial": {"Easy": 0.85, "Medium": 0.60, "Hard": 0.30},
                  "knower": {"Easy": 0.99, "Medium": 0.95, "Hard": 0.88}, "crammer": {"Easy": 0.99, "Medium": 0.95, "Hard": 0.88}}


def run_learner(kind, seed, days=30, questions=("q1", "q2", "q3"), mixed=False):
    """The number of answers after which the estimate first said mastered for one simulated learner, or None when it never did. `mixed` uses the six questions of MIXED_QUESTIONS and each kind's accuracy per difficulty."""
    rng, answers, times = random.Random(seed), [], []
    for number in range(days):
        if mixed:
            question = MIXED_ORDER[number % len(MIXED_ORDER)]
            chance = MIXED_ACCURACY[kind][MIXED_QUESTIONS[question]]
        else:
            question, chance = questions[number % len(questions)], KINDS.get(kind, HIGH_CONFIDENCE_GUESSER)
        answers.append((rng.random() < chance, "high" if kind == "high_guesser" else "medium", question))
        times.append(START + (timedelta(minutes=3 * number) if kind == "crammer" else timedelta(days=number)))
        if mastery_model.estimate(answers, times, MIXED_QUESTIONS if mixed else None)["mastered"]:
            return len(answers)
    return None


def evaluate(learners=400, seed=2026, days=30):
    """{"learners", "days", "false_mastery_guesser", "false_mastery_partial", "false_mastery_crammer", "true_mastery_knower", "median_answers_to_mastery"} over `learners` simulated learners of each kind."""
    reached = {kind: [run_learner(kind, seed + index, days) for index in range(learners)] for kind in KINDS}
    mixed = {kind: [run_learner(kind, seed + index, days, mixed=True) for index in range(learners)] for kind in KINDS}

    def share(kind, table=None):
        return sum(value is not None for value in (table or reached)[kind]) / learners

    high = sum(run_learner("high_guesser", seed + index, days) is not None for index in range(learners)) / learners
    needed = [value for value in reached["knower"] if value is not None]
    return {"learners": learners, "days": days, "false_mastery_guesser": share("guesser"), "false_mastery_partial": share("partial"), "false_mastery_crammer": share("crammer"), "false_mastery_high_confidence_guesser": high,
            "true_mastery_knower": share("knower"), "mixed_false_mastery_guesser": share("guesser", mixed), "mixed_false_mastery_partial": share("partial", mixed),
            "mixed_false_mastery_crammer": share("crammer", mixed), "mixed_true_mastery_knower": share("knower", mixed), "median_answers_to_mastery": median(needed) if needed else None}
