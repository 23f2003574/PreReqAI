"""Does the mastery estimate predict what learners do next? A replay harness, with its limits stated.

The estimate in backend/mastery_model.py (a knowledge-tracing-style update with fixed, reasoned guess, slip, learning and prior values) was never checked against any answers. Its model also predicts something checkable: before each
graded answer, P(correct) = P(knows after learning) * (1 - slip) + (1 - P(knows)) * guess. `replay` walks learners' answer histories in order, makes that prediction before each answer, scores it against the answer given (log loss,
Brier score, expected calibration error over equal-width bins, with the reliability bins) and then updates, exactly as the estimate does. A history with a missing outcome is censored there: the answer is skipped and the state is not
updated. `fit_grid` scores a small grid of parameter variations and `compare` ranks named parameter sets, so a parameter choice can be judged by predictive scores instead of by taste.

What this can and cannot show. On SIMULATED learners generated with known parameters, the harness shows that it scores the true parameters better than wrong ones and recovers them (tests/test_prereqai_calibration.py): a check of the
harness, not of the estimate. On a learner's exported profile (docs/learner-profile-format.md) it measures how well the estimate predicted that learner's own answers. `validity` says what a report may claim: predictive validity
is refused unless the answers are real (not simulated) and there are at least MIN_REAL_LEARNERS learners and MIN_REAL_ANSWERS scored answers; today the repository holds no real learner data, so every shipped report refuses it.
The production thresholds in mastery_model.py are not changed by anything here."""
from typing import Any
import hashlib
import json
import random
from dataclasses import dataclass
from math import log
from pathlib import Path

from backend import mastery_model as mm

MIN_REAL_LEARNERS, MIN_REAL_ANSWERS, BINS = 30, 300, 10
CONFIDENCES, DIFFICULTIES = ("low", "medium", "high"), ("Easy", "Medium", "Hard")
EPS = 1e-6


@dataclass(frozen=True)
class Params:
    prior: float = mm.PRIOR
    learn: float = mm.LEARN
    guess_scale: float = 1.0  # multiplies the estimate's guess probabilities
    slip_scale: float = 1.0


DEFAULT = Params()


def _guess(params, confidence, difficulty):
    return min(mm.MAX_GUESS, mm.GUESS[confidence if confidence in mm.GUESS else "medium"] * mm.DIFFICULTY_GUESS.get(difficulty, 1.0) * params.guess_scale)


def _slip(params, confidence, difficulty):
    return min(mm.MAX_SLIP, mm.SLIP[confidence if confidence in mm.SLIP else "medium"] * mm.DIFFICULTY_SLIP.get(difficulty, 1.0) * params.slip_scale)


def predict(knows, confidence="medium", difficulty="Medium", params=DEFAULT):
    """(P(knows) after the chance to learn, P(the next answer is correct)) for a learner whose P(knows) is `knows`."""
    learned = knows + (1 - knows) * params.learn
    return learned, learned * (1 - _slip(params, confidence, difficulty)) + (1 - learned) * _guess(params, confidence, difficulty)


def update(knows, correct, confidence="medium", difficulty="Medium", params=DEFAULT):
    """P(knows) after one answer: the Bayes step of mastery_model.update with these parameters (identical to it for DEFAULT)."""
    learned = knows + (1 - knows) * params.learn
    if correct:
        confidence = "medium"  # as in mastery_model.guess_slip: a right answer earns the same credit at any stated confidence
    guess, slip = _guess(params, confidence, difficulty), _slip(params, confidence, difficulty)
    if correct:
        return learned * (1 - slip) / (learned * (1 - slip) + (1 - learned) * guess)
    return learned * slip / (learned * slip + (1 - learned) * (1 - guess))


def replay(learners, params=DEFAULT):
    """[(predicted P(correct), outcome 0 or 1)] over every scored answer of `learners` (lists of answers {"correct": True/False/None, "confidence", "difficulty"}); the first answer of a learner is predicted from the prior."""
    pairs = []
    for answers in learners:
        knows = params.prior
        for answer in answers:
            confidence, difficulty = answer.get("confidence", "medium"), answer.get("difficulty", "Medium")
            outcome = answer.get("correct")
            if outcome is None:  # censored: no outcome is known, so nothing is scored and the state is not updated
                continue
            pairs.append((predict(knows, confidence, difficulty, params)[1], 1 if outcome else 0))
            knows = update(knows, bool(outcome), confidence, difficulty, params)
    return pairs


def scores(pairs, bins=BINS):
    """{"n", "log_loss", "brier", "ece", "bins": [{"low", "high", "n", "mean_predicted", "observed"}]} of (prediction, outcome) pairs; every score is None for no pairs."""
    n = len(pairs)
    if not n:
        return {"n": 0, "log_loss": None, "brier": None, "ece": None, "bins": []}
    clipped = [(min(1 - EPS, max(EPS, p)), y) for p, y in pairs]
    table = []
    for index in range(bins):
        low, high = index / bins, (index + 1) / bins
        members = [(p, y) for p, y in clipped if low <= p < high or (index == bins - 1 and p == 1.0) or (index == bins - 1 and p >= high)]
        table.append({"low": low, "high": high, "n": len(members), "mean_predicted": round(sum(p for p, _ in members) / len(members), 4) if members else None,
                      "observed": round(sum(y for _, y in members) / len(members), 4) if members else None})
    ece = sum(b["n"] / n * abs(b["mean_predicted"] - b["observed"]) for b in table if b["n"])
    return {"n": n, "log_loss": round(-sum(y * log(p) + (1 - y) * log(1 - p) for p, y in clipped) / n, 5), "brier": round(sum((p - y) ** 2 for p, y in clipped) / n, 5), "ece": round(ece, 5), "bins": table}


def compare(learners, candidates):
    """{name: scores} for each parameter set in `candidates`, best (lowest log loss) first in the returned order."""
    results = {name: scores(replay(learners, params)) for name, params in candidates.items()}
    return dict(sorted(results.items(), key=lambda item: (item[1]["log_loss"] is None, item[1]["log_loss"] or 0.0)))


def fit_grid(learners, learns=(0.0, 0.05, 0.15, 0.3, 0.5), guess_scales=(0.5, 1.0, 2.0), slip_scales=(0.5, 1.0, 2.0), prior=mm.PRIOR):
    """The Params of the grid with the lowest log loss and its scores (a coarse grid search, not an optimiser: it says which neighbouring values predict better, no more)."""
    best = None
    for learn in learns:
        for guess in guess_scales:
            for slip in slip_scales:
                params = Params(prior, learn, guess, slip)
                result = scores(replay(learners, params))
                if result["log_loss"] is not None and (best is None or result["log_loss"] < best[1]["log_loss"]):
                    best = (params, result)
    return best


def simulate(params=DEFAULT, learners=300, answers=20, seed=2026, missing=0.0):
    """Simulated learners drawn from the model itself with `params`: each starts knowing with probability prior, may learn before each answer, then answers correctly with the slip or guess probability for the confidence and
    difficulty drawn for that answer. `missing` is the share of outcomes left unknown (censored). Deterministic for a seed."""
    rng = random.Random(seed)
    cohort = []
    for _ in range(learners):
        knows, history = rng.random() < params.prior, []
        for _ in range(answers):
            confidence, difficulty = rng.choice(CONFIDENCES), rng.choice(DIFFICULTIES)
            knows = knows or rng.random() < params.learn
            correct = rng.random() < (1 - _slip(params, confidence, difficulty) if knows else _guess(params, confidence, difficulty))
            history.append({"correct": None if rng.random() < missing else correct, "confidence": confidence, "difficulty": difficulty})
        cohort.append(history)
    return cohort


def load_profiles(paths):
    """One answer history per concept from exported learner profiles (JSON files): the graded answers of the concept's questions in time order (those with no known time keep their order, before the timed ones).
    A profile that cannot be read or has no graded answers adds nothing. Difficulty is not exported, so every answer counts as Medium."""
    learners = []
    for path in paths:
        try:
            quiz = json.loads(Path(path).read_text(encoding="utf-8")).get("quiz", {})
        except (OSError, ValueError, AttributeError):
            continue
        by_concept: dict[str, Any] = {}
        for question_id, entry in (quiz.items() if isinstance(quiz, dict) else []):
            if not isinstance(entry, dict):
                continue
            try:
                sequence, moments = mm.timed_sequence_from_counters(entry, question_id)
            except Exception:  # an entry from a format this version cannot read adds nothing
                continue
            for index, (ok, confidence, *_rest) in enumerate(sequence):
                by_concept.setdefault(entry.get("concept", question_id.split(":")[0]), []).append((moments[index] if index < len(moments) and moments[index] is not None else None, index, ok, confidence))
        for concept, items in by_concept.items():
            items.sort(key=lambda item: (item[0] is not None, item[0].timestamp() if item[0] is not None else 0, item[1]))
            learners.append([{"correct": ok, "confidence": confidence, "difficulty": "Medium"} for _, _, ok, confidence in items])
    return learners


def validity(source, learners, scored):
    """What a report may claim. Predictive validity of the estimate needs real answers in numbers; simulated answers and small real sets are refused, with the reason."""
    real = source == "real"
    enough = len(learners) >= MIN_REAL_LEARNERS and scored >= MIN_REAL_ANSWERS
    if real and enough:
        reasons: list[Any] = []
    else:
        reasons = []
        if not real:
            reasons.append("the answers are simulated from the model's own assumptions: this checks the harness, not the estimate")
        if not enough:
            reasons.append(f"{len(learners)} learner histories and {scored} scored answers are under the {MIN_REAL_LEARNERS} and {MIN_REAL_ANSWERS} needed to say anything about real learners")
    return {"predictive_validity_claimed": not reasons, "refused_because": reasons}


def evaluate(learners, source, candidates=None):
    """The report for `learners` (answer histories) from `source` ('real' or 'simulated'): scores of the production parameters, any named alternatives, the reliability bins and what may be claimed."""
    params = {"production": DEFAULT, **(candidates or {})}
    results = compare(learners, params)
    scored = results["production"]["n"]
    digest = hashlib.sha256(json.dumps(learners, sort_keys=True, default=str).encode()).hexdigest()[:16]
    return {"source": source, "learners": len(learners), "scored_answers": scored, "censored_answers": sum(a.get("correct") is None for h in learners for a in h), "data_digest": digest,
            "scores": results, "validity": validity(source, learners, scored),
            "production_parameters": {"prior": mm.PRIOR, "learn": mm.LEARN, "guess": mm.GUESS, "slip": mm.SLIP}}


def render(report):
    lines = [f"MASTERY CALIBRATION ({report['source']} answers): {report['learners']} learner histories, {report['scored_answers']} scored answers, {report['censored_answers']} with no known outcome (data {report['data_digest']})"]
    for name, result in report["scores"].items():
        lines.append(f"  {name:<22} log loss {result['log_loss']}  Brier {result['brier']}  ECE {result['ece']}")
    production = report["scores"]["production"]
    lines.append("  reliability of the production parameters (predicted -> observed): " + ", ".join(f"{b['mean_predicted']:.2f}->{b['observed']:.2f} (n={b['n']})" for b in production["bins"] if b["n"]))
    claim = report["validity"]
    lines.append("predictive validity: " + ("claimed (real answers, enough of them)" if claim["predictive_validity_claimed"] else "NOT claimed: " + "; ".join(claim["refused_because"])))
    return "\n".join(lines)
