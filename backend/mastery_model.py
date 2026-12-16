"""An uncertainty-aware estimate of whether a learner has mastered a concept, from objectively graded answers only.

A deterministic Bayesian-knowledge-tracing-style update. The state is P(learner knows the concept). Before each graded answer the learner may have learned it (LEARN); then the answer is evidence:
* a correct answer is likelier from someone who knows it than from a guess. The guess probability depends on how sure the learner said they were: 0.35 (low), 0.25 (medium, the chance
  of a four-option question), 0.15 (high);
* a wrong answer is likelier from someone who does not know it, and a confident wrong answer is the strongest evidence of that: the slip probability is 0.20 (low), 0.10 (medium), 0.05 (high).
Self-reported answers never enter. The result carries the probability and its CREDIBLE_LEVEL (90%) credible interval `low`..`high` from the robust ability-grid posterior (ability_posterior). A concept counts as mastered only when p >= MASTERED_P, the lower end of the interval reaches
MASTERED_LOWER, at least MIN_ANSWERS answers were graded and at least MIN_QUESTIONS different questions were answered correctly and no more than MAX_CONFIDENT_WRONG answers were confidently wrong, so three lucky guesses (p about 0.98, lower end about 0.86) are
not enough: the answer minimum is what stops them. The parameters are fixed, reasoned values, NOT fitted to real learners: the probabilities are an explainable ranking of evidence, not calibrated predictions.
Forgetting (`apply_decay`, used by learner_profile.mastery): without new graded evidence the probability falls toward PRIOR and its interval only widens, toward the no-evidence interval (forgetting adds uncertainty, it never removes it); 90% of the distance above the prior is assumed kept after each review interval (the question's own `interval_hours`, at least a day), counted from the latest graded answer (its schema 3 time, else last_seen). A concept mastered at its last answer lapses to "needs_refresh" once the decayed probability is below REFRESH_P (0.80) and returns to mastered when new graded answers arrive. These numbers are a reasoned heuristic, NOT a forgetting curve fitted to learners and not a calibrated probability.
A profile keeps each question's counters and its most recent graded answers in order (`graded_history`); `sequence_from_counters` uses those as given and rebuilds only the older answers, which survive as counters, in a canonical order (earlier correct answers, then the misses)."""
from typing import Any
from datetime import timedelta
from math import exp, lgamma, log, sqrt

RETENTION_AT_INTERVAL, MIN_INTERVAL_DAYS, REFRESH_P = 0.90, 1.0, 0.80

DIFFICULTY_GUESS = {"Easy": 1.4, "Medium": 1.0, "Hard": 0.6}  # a question's difficulty scales how likely a right answer is without knowing the concept (an easy one is often got right by elimination) ...
DIFFICULTY_SLIP = {"Easy": 0.6, "Medium": 1.0, "Hard": 1.6}  # ... and how likely someone who knows it is to miss it (a hard one is missed by knowers too): a right answer to a hard question, and a miss of an easy one, say the most
MAX_GUESS, MAX_SLIP = 0.60, 0.40
RUN_WEIGHT = {"Easy": 0.75, "Medium": 1.0, "Hard": 1.25}
RUN_CONFIDENCE = {"low": 1.0, "medium": 1.0, "high": 1.0}  # stated confidence earns no extra weight in a perfect run (it was 0.75 / 1.0 / 1.75: four right answers at "high" were mastery, at "medium" they were not)  # a confident right answer is less likely a guess (GUESS high is 0.15, medium 0.25), so it is worth more of a run
PRIOR, LEARN = 0.30, 0.15
CREDIBLE_LEVEL = 0.90  # the credible interval of the mastery probability (the lower end is its 5th percentile, the one-sided 95% bound the normal interval used)
GUESS = {"low": 0.35, "medium": 0.25, "high": 0.15}
SLIP = {"low": 0.20, "medium": 0.10, "high": 0.05}
MASTERED_ABILITY_P = 0.45  # mastery also needs P(ability >= ABILITY_BAR) at least this high under ability_posterior (4 right answers give 0.54, 6 give 0.67)
MASTERED_P, MASTERED_LOWER, MIN_ANSWERS, MIN_QUESTIONS, Z = 0.95, 0.85, 4, 2, 1.645
SPACING_HOURS, MIN_BLOCKS = 12.0, 2  # answers given within SPACING_HOURS of the first answer of a block are one block of evidence; durable mastery needs MIN_BLOCKS blocks (see `spaced_blocks`)
REPEAT_WEIGHT, QUESTION_CAP = 0.7, 1.5  # the nth answer to the same question moves the estimate REPEAT_WEIGHT ** (n - 1) as far as a first answer (a repeated question is partly remembered, not fresh evidence), and one question is worth at most QUESTION_CAP independent answers however often it is repeated
MIN_EFFECTIVE = 3.0  # durable mastery needs at least this many independent answers' worth of evidence once repeats are discounted and capped: four answers on two questions (1.5 + 1.5) reach it, one question asked three or five times plus one other (1.5 + 1) does not
RECENT_ANSWERS = 2  # durable mastery needs the latest RECENT_ANSWERS answers (in time order) to be correct: a recent miss is evidence the earlier successes may no longer hold
MAX_CONFIDENT_WRONG = 1  # a learner who was confidently wrong twice has not shown understanding, whatever they answered since (the rule the streak-based mastery had)
PERFECT_LOWER = 0.66  # a history with no miss must still reach this Wilson lower bound (4 right answers give 0.60, 5 give 0.65, 6 give 0.69; on 400 simulated 60-percent learners a run of 4 let 14 percent through, 6 lets 7 percent). Easy answers count 0.75 of an answer and Hard ones 1.25 (RUN_WEIGHT), low-confidence ones 0.75 and high-confidence ones 1.75 (RUN_CONFIDENCE): a lucky run of correct answers is not enough on its own
ACCURACY_LOWER, ACCURACY_Z = 0.70, 1.645  # sustained accuracy: the one-sided (95%) Wilson lower bound of the share of graded answers that were correct must reach ACCURACY_LOWER. A learner who is right 60 percent of the time
# passes the probability test by luck of the draw at some point in thirty answers (33 percent of simulated ones did); a history that contains misses must show it (a 95 percent knower with a slip needs a longer run). A history with no miss is judged as before: four right answers still count, which leaves a 60 percent learner a 0.6**4 chance of a lucky opening run.
CONFIDENCE_P = {"low": 0.4, "medium": 0.65, "high": 0.9}  # what each stated confidence claims about being right, for the Brier score


def answer_space(question_id):
    """The effective number of equally likely answers a blind guesser chooses among, from the item's actual format (never from its wording): `claim~` true/false items 2, `order~` items (three sentences in order) 6, a quiz-bank
    question answered as a four-option choice 1 + the related distractors among its three + half of each unrelated one (a learner can often rule out an answer to another concept's question), a cloze, equation or unknown
    item None (the confidence-based guess stands). Legacy attempts carry no format, so the id decides; an id this function does not know keeps the conservative fixed guess."""
    text = str(question_id or "")
    if text.startswith("claim~"):
        return 2.0
    if text.startswith("order~"):
        return 6.0
    if text in _SPACE:
        return _SPACE[text]
    if ":" not in text or "~" in text:
        return None
    difficulty_of(text)  # loads the bank
    if text not in _LEVELS:
        return None
    try:
        from backend.tutor import diagnostic

        related, _, _ = diagnostic.distractor_pool(text)
        strong = min(len(related), diagnostic.OPTIONS - 1)
        _SPACE[text] = 1.0 + strong + 0.5 * (diagnostic.OPTIONS - 1 - strong)
    except Exception:  # an id the bank cannot resolve: no option-space claim
        _SPACE[text] = None
    return _SPACE[text]


def _betacf(a, b, x):
    """Continued fraction of the regularised incomplete beta function (modified Lentz)."""
    tiny, c, d = 1e-300, 1.0, 1.0 - (a + b) * x / (a + 1.0)
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 300):
        for numerator in (m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m)), -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1))):
            d = 1.0 + numerator * d
            d = 1.0 / (d if abs(d) > tiny else tiny)
            c = 1.0 + numerator / (c if abs(c) > tiny else tiny)
            h *= d * c
        if abs(d * c - 1.0) < 1e-12:
            break
    return h


def beta_cdf(x, a, b):
    """P(X <= x) for X ~ Beta(a, b)."""
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    front = exp(lgamma(a + b) - lgamma(a) - lgamma(b) + a * log(x) + b * log(1 - x))
    return front * _betacf(a, b, x) / a if x < (a + 1) / (a + b + 2) else 1 - front * _betacf(b, a, 1 - x) / b


def credible_interval(p, evidence, level=CREDIBLE_LEVEL):
    """The equal-tailed `level` credible interval of a mastery probability whose posterior is Beta(p * k, (1 - p) * k), k = the evidence (answers' worth, at least 1): it stays inside [0, 1], is skewed toward the middle near the ends (where a normal interval is not), and is wider with less evidence. Returns (low, high)."""
    k = max(evidence, 1.0)
    p = min(max(p, 1e-6), 1 - 1e-6)
    a, b, tail = p * k, (1 - p) * k, (1 - level) / 2
    out = []
    for target in (tail, 1 - tail):
        lo, hi = 0.0, 1.0
        for _ in range(60):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if beta_cdf(mid, a, b) < target else (lo, mid)
        out.append((lo + hi) / 2)
    return min(out[0], p), max(out[1], p)  # a very skewed posterior (little evidence, p near an end) can put its mean outside the equal-tailed interval: the interval always holds the estimate it belongs to


def guess_slip(confidence="medium", difficulty="Medium", space=None, correct=None):
    """(guess, slip) of one answer: the chance of a right answer without knowing and of a wrong one despite knowing."""
    confidence = confidence if confidence in GUESS else "medium"
    if correct:
        confidence = "medium"  # a RIGHT answer earns the same credit whatever certainty was claimed: typing "high" is free, so it must never buy mastery. Only a wrong answer reads the stated confidence (a sure miss says more against knowing it), and that can only lower an estimate
    guess = min(MAX_GUESS, GUESS[confidence] * DIFFICULTY_GUESS.get(difficulty, 1.0))
    guess = max(guess, 1.0 / space) if space and space >= 1.0 else guess  # chance alone is right 1/space of the time, whatever the learner said about confidence
    return guess, min(MAX_SLIP, SLIP[confidence] * DIFFICULTY_SLIP.get(difficulty, 1.0))


def update(p, correct, confidence="medium", difficulty="Medium", space=None):
    """P(knows) after one graded answer to a question of the given difficulty (Easy, Medium or Hard; anything else counts as Medium) and the number of equally likely answers (`answer_space`; None leaves the guess probability as the confidence and difficulty set it)."""
    p = p + (1 - p) * LEARN
    guess, slip = guess_slip(confidence, difficulty, space, correct)
    if correct:
        return p * (1 - slip) / (p * (1 - slip) + (1 - p) * guess)
    return p * slip / (p * slip + (1 - p) * (1 - guess))


def wilson_lower(correct, total, z=ACCURACY_Z):
    """The Wilson score lower bound (one-sided at z=1.645, 95%) of a proportion `correct` / `total`; 0.0 without answers."""
    if total <= 0:
        return 0.0
    share, z2 = correct / total, z * z
    return max(0.0, (share + z2 / (2 * total) - z * sqrt(share * (1 - share) / total + z2 / (4 * total * total))) / (1 + z2 / total))


def spaced_blocks(times):
    """How many separate blocks of evidence `times` (datetimes, None for an answer of unknown time) make: a block starts at the first answer at least SPACING_HOURS after the start of the previous block, so a cramming
    session is one block however many answers it holds. An answer of unknown time (a profile saved before schema 3, or an answer that rolled out of the kept history) never makes a block of its own: it is
    assumed to share the block of the earliest known answer, the conservative reading, so old untimed answers plus one sitting are still one block. With no known time at all this is 1 when there are answers."""
    times = list(times)
    known = sorted(t for t in times if t is not None)
    blocks, start = 0, None
    for moment in known:
        if start is None or (moment - start).total_seconds() >= SPACING_HOURS * 3600:
            blocks, start = blocks + 1, moment
    return blocks if known else (1 if times else 0)


def last_block_start(times):
    """The start time of the newest block of evidence in `times` (see spaced_blocks), or None when no time is known."""
    start = None
    for moment in sorted(t for t in times if t is not None):
        if start is None or (moment - start).total_seconds() >= SPACING_HOURS * 3600:
            start = moment
    return start


_LEVELS: dict = {}
_SPACE: dict = {}


def difficulty_of(question_id, difficulties=None):
    """The difficulty of a question: from `difficulties` ({question id: level}) when given, else from the quiz bank; None for a question that is in neither (a paper-made question, a simulated one)."""
    if difficulties is not None and question_id in difficulties:
        return difficulties[question_id]
    if not _LEVELS:
        try:
            from backend.tutor.quiz_session import ASKABLE

            _LEVELS.update({f"{concept}:{n}": item["difficulty"] for concept, items in ASKABLE.items() for n, item in enumerate(items, start=1)})
        except Exception:  # the bank cannot be loaded: every question counts as Medium
            _LEVELS["_"] = None
    return _LEVELS.get(question_id)


MODEL_VERSION = 2
GRID, ABILITY_BAR = 400, 0.80  # the posterior is computed exactly on a grid of GRID ability values; "mastered ability" means ability >= ABILITY_BAR


# Parameter uncertainty. The guess and slip of every item are assumptions (guess_slip); a learner whose true guess is 0.50 on an item the model gives 0.25 looks more able than they are, and a 90% interval that
# ignores this covers the true ability only 73% of the time (python -m backend.prereqai_eval --stress, before this change). `robust=True` therefore averages the posterior over a declared prior on how far the
# true parameters are from the nominal ones: ONE guess factor and ONE slip factor shared by all items of the learner (a learner's guessing habit does not change between questions). The factors and weights
# are assumptions chosen to span the plausible ranges (guess up to about 0.5 and slip up to about 0.25 on a Medium item), not fitted to learners.
GUESS_FACTORS = ((1.0, 0.5), (1.5, 0.3), (2.0, 0.2))
SLIP_FACTORS = ((1.0, 0.5), (1.5, 0.3), (2.5, 0.2))


def ability_posterior(items, level=CREDIBLE_LEVEL, robust=False):
    """The exact posterior of a learner's ABILITY theta on a concept (the share of its items they can answer by knowledge) after `items` = [(correct, guess, slip, weight)].
    Model (declared assumptions, simulated coverage only, never fitted to real learners): theta ~ Beta(1, 1) before any answer; an answer is right with probability theta (1 - slip) + (1 - theta) guess, given the item's guess and slip
    (guess_slip); each answer's likelihood is raised to its weight (repeats of a question count REPEAT_WEIGHT ** (n - 1), a tempered likelihood). With `robust` the guess and slip of all items are scaled by one shared factor
    each (GUESS_FACTORS, SLIP_FACTORS) and the posterior is the prior-weighted mixture over the nine combinations, so wrong nominal parameters widen the interval instead of silently shifting it.
    Returns {"mean", "low", "high", "p_mastered_ability" (P(theta >= ABILITY_BAR)), "evidence" (sum of weights)}. No answers return the prior (mean 0.5, a wide interval), so zero and one answer differ."""
    thetas = [(i + 0.5) / GRID for i in range(GRID)]
    grouped: dict[tuple, float] = {}
    for correct, guess, slip, weight in items:
        key = (bool(correct), round(guess, 6), round(slip, 6))
        grouped[key] = grouped.get(key, 0.0) + weight  # identical answers (same outcome, guess and slip) add their weights: the same tempered log-likelihood, computed once
    scales = [(g, s, wg * ws) for g, wg in GUESS_FACTORS for s, ws in SLIP_FACTORS] if robust else [(1.0, 1.0, 1.0)]
    mixture = [0.0] * GRID
    for g_scale, s_scale, prior_weight in scales:
        logs = [0.0] * GRID
        for (correct, guess, slip), weight in grouped.items():
            guess_, slip_ = min(MAX_GUESS, guess * g_scale), min(MAX_SLIP, slip * s_scale)
            for i, theta in enumerate(thetas):
                right = theta * (1 - slip_) + (1 - theta) * guess_
                logs[i] += weight * log(max(right if correct else 1 - right, 1e-12))
        top = max(logs)
        mass = [exp(value - top) for value in logs]
        total = sum(mass)
        # the marginal likelihood of this combination (the average over theta under the flat prior) is what weights it in the mixture
        evidence_here = exp(top) * total / GRID if robust else 1.0
        for i, value in enumerate(mass):
            mixture[i] += prior_weight * evidence_here * value / total
    total = sum(mixture)
    mass = [value / total for value in mixture]
    tail, cumulative, low, high = (1 - level) / 2, 0.0, None, None
    for theta, value in zip(thetas, mass):
        cumulative += value
        if low is None and cumulative >= tail:
            low = theta
        if high is None and cumulative >= 1 - tail:
            high = theta
    return {"mean": sum(t * v for t, v in zip(thetas, mass)), "low": low, "high": high, "p_mastered_ability": sum(v for t, v in zip(thetas, mass) if t >= ABILITY_BAR), "evidence": sum(w for _, _, _, w in items)}


RAPID_GUESS_SECONDS = 3.0  # PROVISIONAL, not fitted to learners: an answer to a served multiple-choice question given in under this many seconds is treated as a rapid guess (a fixed threshold of a few seconds, as in the rapid-guessing literature, e.g. Wise & Kong 2005); it is left out of the evidence


def rapid_guess(seconds):
    """True when an answer's response time (seconds from serving, None when unknown) is below RAPID_GUESS_SECONDS: too fast to have read the question, so it says nothing about what the learner knows.
    Answers without a time (older sessions, typed answers) are never rapid guesses."""
    return isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and seconds < RAPID_GUESS_SECONDS


def estimate(answers, times=None, difficulties=None):
    """{"p", "low", "high", "answers", "questions_correct", "mastered", "reason"} from [(correct, confidence, question_id)] in the order given; None when there are none.
    `times` (one datetime or None per answer, optional) adds the spacing rule: when any answer has a known time, mastery also needs MIN_BLOCKS blocks of evidence (`spaced_blocks`), so answers given in one sitting
    never establish durable mastery however well they went; the result then carries `spaced_blocks`. With no times given (or none known, as in profiles saved before schema 3) the rule is not applied."""
    answers = list(answers)
    if not answers:
        return None
    p_knows = PRIOR
    seen: dict[str, Any] = {}
    per_question: dict[str, Any] = {}
    items = []
    levels = [difficulty_of(question, difficulties) for _, _, question in answers]
    for (correct, confidence, question), level in zip(answers, levels):
        space = answer_space(question)
        seen[question] = seen.get(question, 0) + 1
        weight = REPEAT_WEIGHT ** (seen[question] - 1)  # evidence of a question already answered counts less (a partial update toward the full one)
        items.append((correct, *guess_slip(confidence, level or "Medium", space, correct), weight))
        p_knows, per_question[question] = p_knows + weight * (update(p_knows, correct, confidence, level or "Medium", space) - p_knows), per_question.get(question, 0.0) + weight
    weight_total = sum(min(QUESTION_CAP, value) for value in per_question.values())
    n = len(answers)
    posterior = ability_posterior(items)  # the nominal posterior drives the mastery decision (its error rates under wrong guess/slip are measured by --stress); the REPORTED estimate and interval average over guess/slip uncertainty
    robust = ability_posterior(items, robust=True)
    low, high = robust["low"], robust["high"]
    questions = len({q for correct, _, q in answers if correct})
    confident_wrong = sum(1 for correct, confidence, _ in answers if not correct and confidence == "high")
    timed = times is not None and any(t is not None for t in times)
    blocks = spaced_blocks(times) if timed else None
    ready_at = last_block_start(times) + timedelta(hours=SPACING_HOURS) if timed else None
    spaced = not timed or (blocks or 0) >= MIN_BLOCKS
    order = sorted(range(n), key=lambda i: (0,) if not timed or times[i] is None else (1, times[i]))  # time order; answers of unknown time are the oldest
    recent_miss = any(not answers[i][0] for i in order[-RECENT_ANSWERS:])
    accuracy_low = wilson_lower(sum(1 for correct, _, _ in answers if correct), n)
    right = sum(1 for correct, _, _ in answers if correct)
    run = sum(RUN_WEIGHT.get(level, 1.0) * RUN_CONFIDENCE.get(confidence, 1.0) for (_, confidence, _), level in zip(answers, levels))
    accurate = (right == n and wilson_lower(run, run) >= PERFECT_LOWER) or accuracy_low >= ACCURACY_LOWER  # a history with no miss is judged by the probability and answer-count rules as before; one with misses must also show sustained accuracy
    known_levels = [level for level in levels if level]
    depth = not known_levels or any(correct and level in ("Medium", "Hard") for (correct, _, _), level in zip(answers, levels))  # questions of known difficulty: right answers to Easy ones alone cannot establish mastery
    mastered = depth and accurate and p_knows >= MASTERED_P and posterior["p_mastered_ability"] >= MASTERED_ABILITY_P and n >= MIN_ANSWERS and questions >= MIN_QUESTIONS and confident_wrong <= MAX_CONFIDENT_WRONG and spaced and not recent_miss and weight_total >= MIN_EFFECTIVE - 1e-9
    if mastered:
        reason = f"estimated ability {robust['mean']:.2f} (90% credible interval {low:.2f}-{high:.2f}; {posterior['p_mastered_ability']:.2f} chance that it is at least {ABILITY_BAR:.2f}) from {n} graded answers on {questions} different questions"
    else:
        need = []
        if p_knows < MASTERED_P or posterior["p_mastered_ability"] < MASTERED_ABILITY_P:
            need.append(f"the knowledge probability is {p_knows:.2f} and the chance that the ability is at least {ABILITY_BAR:.2f} is {posterior['p_mastered_ability']:.2f}; mastery needs {MASTERED_P:.2f} and {MASTERED_ABILITY_P:.2f}")
        if n < MIN_ANSWERS:
            need.append(f"only {n} graded answer{'s' if n != 1 else ''} (at least {MIN_ANSWERS} needed)")
        if confident_wrong > MAX_CONFIDENT_WRONG:
            need.append(f"{confident_wrong} confidently wrong answers (mastery allows at most {MAX_CONFIDENT_WRONG})")
        if questions < MIN_QUESTIONS:
            need.append(f"only {questions} question{'s' if questions != 1 else ''} answered correctly (at least {MIN_QUESTIONS} different ones needed)")
        if not accurate and n >= MIN_ANSWERS:
            need.append(f"accuracy is not yet shown to be sustained: the lower bound of the share of correct answers is {accuracy_low:.2f} ({sum(1 for correct, _, _ in answers if correct)} of {n}); mastery needs {ACCURACY_LOWER:.2f}")
        if weight_total < MIN_EFFECTIVE - 1e-9 and n >= MIN_ANSWERS:
            need.append(f"the answers are only worth {weight_total:.2f} independent answers because questions were repeated (at least {MIN_EFFECTIVE:g} needed): answer other questions")
        if not depth:
            need.append("every correct answer so far was to an Easy question: answer a Medium or Hard one correctly")
        if recent_miss and n >= MIN_ANSWERS:
            need.append(f"one of the last {RECENT_ANSWERS} answers was wrong (recent_miss): answer correctly {RECENT_ANSWERS} times in a row to show the earlier success still holds")
        if not spaced:
            need.append(f"all answers fall in {blocks} block of evidence (answers at least {SPACING_HOURS:.0f} hours apart start a new block); durable mastery needs {MIN_BLOCKS}: answer again on another day (from {ready_at.strftime('%Y-%m-%d %H:%M') if ready_at else ''} UTC)")
        reason = "; ".join(need)
    mean = min(max(robust["mean"], low), high)  # the mean of a grid posterior lies inside its own equal-tailed interval except at a grid edge: it never leaves it
    return {"p": round(mean, 3), "p_knows": round(p_knows, 3), "quantity": "ability", "low": round(low, 3), "high": round(high, 3), "posterior": {"model": "ability-grid", "version": MODEL_VERSION, **{k: round(v, 4) for k, v in posterior.items()}, "robust": {k: round(v, 4) for k, v in robust.items()}}, "p_mastered_ability": round(posterior["p_mastered_ability"], 3), "answers": n, "questions_correct": questions, "mastered": mastered, "recent_miss": recent_miss, "effective_answers": round(weight_total, 2), "accuracy_low": round(accuracy_low, 3), "reason": reason, **({"spaced_blocks": blocks, **({"spacing_ready_at": ready_at.strftime("%Y-%m-%dT%H:%M:%SZ") if ready_at else None} if not spaced else {})} if timed else {})}


_CONFIDENCE_OF_CODE = {"l": "low", "m": "medium", "h": "high"}


def decode_timed_history(history):
    """[(correct, confidence, time or None)] from an entry's `graded_history` codes ("1h@2026-11-23T13:03:48Z": correct, high confidence, given at that UTC time; "0l": wrong with low confidence and no known time),
    in the order the answers were given; codes that are not valid are skipped."""
    from backend import spaced_review

    result = []
    for code in history or []:
        if not isinstance(code, str) or len(code) < 2 or code[0] not in "01" or code[1] not in _CONFIDENCE_OF_CODE or (len(code) > 2 and code[2] != "@"):
            continue
        result.append((code[0] == "1", _CONFIDENCE_OF_CODE[code[1]], spaced_review.parse_time(code[3:]) if len(code) > 3 else None))
    return result


def decode_history(history):
    """[(correct, confidence)] from an entry's `graded_history` codes, in the order the answers were given (see decode_timed_history); codes that are not valid are skipped."""
    return [(ok, confidence) for ok, confidence, _ in decode_timed_history(history)]


def _canonical(attempts, correct, streak, sure_right, sure_wrong, question_id):
    wrong = max(0, attempts - correct)
    streak = min(streak, correct)
    sure_right, sure_wrong = min(sure_right, correct), min(sure_wrong, wrong)
    rights = ["high"] * sure_right + ["medium"] * (correct - sure_right)
    wrongs = ["high"] * sure_wrong + ["medium"] * (wrong - sure_wrong)
    early, late = rights[:max(0, correct - streak)], rights[max(0, correct - streak):]
    return [(True, c, question_id) for c in early] + [(False, c, question_id) for c in wrongs] + [(True, c, question_id) for c in late]


def timed_sequence_from_counters(entry, question_id=""):
    """(sequence_from_counters(...), times): the same answers and, for each, the datetime it was given. An answer rebuilt from counters (it rolled out of the kept history) is dated by the entry's
    `graded_first_at`, the time of its first timed answer, so what the history forgot is still known to have happened no later than the answers that replaced it; without that field (profiles saved before
    it existed) or for an answer recorded without a time the time is None (see spaced_blocks)."""
    from backend import spaced_review

    sequence = sequence_from_counters(entry, question_id)
    recent = decode_timed_history(entry.get("graded_history"))
    recent = recent[-len(sequence):] if sequence else []
    first = spaced_review.parse_time(entry.get("graded_first_at"))
    return sequence, [first] * (len(sequence) - len(recent)) + [t for _, _, t in recent]


def sequence_from_counters(entry, question_id=""):
    """[(correct, confidence, question_id)] for one profile question entry's assessed answers; [] for an entry without any.
    The most recent answers are kept as they were given (`graded_history`, at most spaced_review.HISTORY_LIMIT of them, with their real order and their low, medium or high confidence). Answers
    older than that, or from a profile saved before the history existed, are known only as counters, so they are rebuilt in a canonical order placed BEFORE the history (earlier correct
    answers, then the misses; every answer without a recorded confidence counts as medium, and a confident one as high): an approximation, and the conservative one (misses after the successes)."""
    history = decode_history(entry.get("graded_history"))
    attempts, correct = entry.get("graded_attempts", 0), entry.get("graded_correct", 0)
    if not history:
        return _canonical(attempts, correct, entry.get("graded_streak", 0), entry.get("high_confidence_right", 0), entry.get("high_confidence_wrong", 0), question_id)
    history = history[-attempts:] if attempts else []
    older = max(0, attempts - len(history))
    kept_right = sum(1 for ok, _ in history if ok)
    sure_right_kept, sure_wrong_kept = sum(1 for ok, c in history if ok and c == "high"), sum(1 for ok, c in history if not ok and c == "high")
    rebuilt = _canonical(older, min(older, max(0, correct - kept_right)), 0, max(0, entry.get("high_confidence_right", 0) - sure_right_kept),
                         max(0, entry.get("high_confidence_wrong", 0) - sure_wrong_kept), question_id) if older else []
    return rebuilt + [(ok, confidence, question_id) for ok, confidence in history]


def estimate_entries(entries):
    """The estimate for a concept's profile question entries ([(question_id, entry)] in a fixed order); None when none has an assessed answer."""
    answers, times = [], []
    for question_id, entry in entries:
        sequence, moments = timed_sequence_from_counters(entry, question_id)
        answers.extend(sequence)
        times.extend(moments)
    # The questions' histories are concatenated above, which is not the order the answers were given in: put them in time order (untimed answers, the oldest, keep their place first; ties keep entry order)
    order = sorted(range(len(answers)), key=lambda i: (0,) if times[i] is None else (1, times[i]))
    return estimate([answers[i] for i in order], [times[i] for i in order])


def estimate_attempts(attempts):
    """The estimate from a session's attempt dicts of one concept, in the order they were made; only graded attempts count. An attempt carries `at`, the UTC time it was given, from the day attempts were
    timestamped: with any time known the spacing rule applies exactly as for a profile (answers of one sitting are one block and never durable mastery); a session whose attempts have no time at all keeps
    the earlier behaviour (no spacing rule), and the result then says so with `timed: False`."""
    from backend import spaced_review

    graded = [a for a in attempts if a.get("graded")]
    times = [spaced_review.parse_time(a.get("at")) for a in graded]
    result = estimate([(bool(a["correct"]), a.get("confidence", "medium"), a["question_id"]) for a in graded], times)
    if result is not None:
        result["timed"] = any(t is not None for t in times)
        rapid = sum(1 for a in attempts if a.get("evidence") == "rapid")
        if rapid:
            result["rapid_answers"] = rapid
            result["reason"] += f"; {rapid} answer{'s' if rapid != 1 else ''} given in under {RAPID_GUESS_SECONDS:g} seconds {'were' if rapid != 1 else 'was'} left out as rapid guesses (a provisional threshold, not fitted to learners)"
    return result


def calibration(attempts):
    """{"answers", "brier", "by_confidence": {level: {answers, accuracy}}} over the graded attempts: the Brier score of the confidence the learner stated (low 0.4, medium 0.65, high 0.9 as the
    probability of being right) against what happened; lower is better, 0.25 is what saying 0.5 every time scores. None without graded answers. This describes the learner's own
    self-assessment, not the model."""
    graded = [a for a in attempts if a.get("graded")]
    if not graded:
        return None
    score = sum((CONFIDENCE_P.get(a.get("confidence"), 0.65) - bool(a["correct"])) ** 2 for a in graded) / len(graded)
    levels: dict[str, Any] = {}
    for a in graded:
        level = levels.setdefault(a.get("confidence") if a.get("confidence") in CONFIDENCE_P else "medium", {"answers": 0, "correct": 0})
        level["answers"] += 1
        level["correct"] += bool(a["correct"])
    return {"answers": len(graded), "brier": round(score, 3), "by_confidence": {k: {"answers": v["answers"], "accuracy": round(v["correct"] / v["answers"], 2)} for k, v in sorted(levels.items())}}


RETENTION_MIN, RETENTION_MAX, RETENTION_PRIOR_SD = 0.70, 0.98, 0.05  # a learner's estimated retention stays in this range and is pulled toward RETENTION_AT_INTERVAL (a normal prior with this spread)
MIN_RETENTION_EVENTS, MIN_RETENTION_QUESTIONS, MIN_GAP_DAYS, RETENTION_GUESS = 8, 3, 1.0, 0.25  # evidence needed before the default is adjusted; a gap shorter than a day is not forgetting; the chance of a right answer without remembering


def retention_events(entries):
    """[(gap_days, interval_days, recalled, question_index)] from profile question entries: each time a question answered correctly was answered again at least MIN_GAP_DAYS later (both answers timed), whether the learner got it right again.
    Only a question the learner had right counts (a wrong first answer says nothing about forgetting), and only graded answers."""
    events = []
    for index, entry in enumerate(entries):
        history = [item for item in decode_timed_history(entry.get("graded_history")) if item[2] is not None]
        interval = max(MIN_INTERVAL_DAYS, float(entry.get("graded_interval_hours", entry.get("interval_hours", 72.0))) / 24)
        for (was_right, _c, before), (now_right, _d, after) in zip(history, history[1:]):
            gap = (after - before).total_seconds() / 86400
            if was_right and gap >= MIN_GAP_DAYS:
                events.append((gap, interval, now_right, index))
    return events


def learner_retention(entries):
    """{"retention", "status", "events", "questions", "default", "bounds"}: the share still known after one review interval, from this learner's own re-answered questions. "default" (RETENTION_AT_INTERVAL, exactly the earlier
    behaviour) below MIN_RETENTION_EVENTS events from at least MIN_RETENTION_QUESTIONS different questions; otherwise "estimated": the most probable value in [RETENTION_MIN, RETENTION_MAX] given those events (a right answer has
    probability guess + (1 - guess) * r ** (gap / interval)) and a normal prior around the default, so one odd review moves it little. Estimated from the learner's data; NOT validated against real learners."""
    events = retention_events(list(entries))
    questions = len({e[3] for e in events})
    base = {"default": RETENTION_AT_INTERVAL, "bounds": [RETENTION_MIN, RETENTION_MAX], "events": len(events), "questions": questions}
    if len(events) < MIN_RETENTION_EVENTS or questions < MIN_RETENTION_QUESTIONS:
        return {**base, "retention": RETENTION_AT_INTERVAL, "status": "default"}
    best, best_score = RETENTION_AT_INTERVAL, None
    steps = int(round((RETENTION_MAX - RETENTION_MIN) / 0.005))
    for step in range(steps + 1):
        r = RETENTION_MIN + step * 0.005
        score = -((r - RETENTION_AT_INTERVAL) ** 2) / (2 * RETENTION_PRIOR_SD ** 2)
        for gap, interval, recalled, _q in events:
            p = RETENTION_GUESS + (1 - RETENTION_GUESS) * r ** (gap / interval)
            score += log(p if recalled else 1 - p)
        if best_score is None or score > best_score:
            best, best_score = r, score
    return {**base, "retention": round(min(RETENTION_MAX, max(RETENTION_MIN, best)), 3), "status": "estimated"}


def retention(days, interval_days, rate=RETENTION_AT_INTERVAL):
    """The share of what was known that is assumed still known `days` after the last evidence: RETENTION_AT_INTERVAL (0.90) when `days` equals the review interval, falling by that factor for each further interval
    (RETENTION_AT_INTERVAL ** (days / interval)); 1.0 at once and never rising with time. The interval is the question's own review interval, never shorter than MIN_INTERVAL_DAYS."""
    return rate ** (max(0.0, days) / max(MIN_INTERVAL_DAYS, interval_days))


def decay(p, days, interval_days, rate=RETENTION_AT_INTERVAL):
    """`p` after `days` without new evidence: it falls toward the prior PRIOR (what a learner with no evidence is assumed to know) by the retention factor, so it never rises, never drops below PRIOR and equals `p` at day 0."""
    return PRIOR + (p - PRIOR) * retention(days, interval_days, rate) if p > PRIOR else p


def last_evidence_time(entries):
    """The latest time a graded answer was given among profile question entries: the newest timestamp in a schema 3 `graded_history`, else (schema 2 answers carry none) the entry's `last_seen`; None when no entry has a graded answer."""
    from backend import spaced_review

    times = []
    for entry in entries:
        if not entry.get("graded_attempts"):
            continue
        timed = [t for _, _, t in decode_timed_history(entry.get("graded_history")) if t is not None]
        seen = spaced_review.parse_time(entry.get("last_seen"))
        times.append(max(timed) if timed else seen)
    return max((t for t in times if t is not None), default=None)


def days_until_lapse(p, interval_days, rate=RETENTION_AT_INTERVAL):
    """Days after the last graded answer at which a concept whose estimate was `p` then falls below REFRESH_P under `decay` (the exact solution of PRIOR + (p - PRIOR) * retention(days) = REFRESH_P); 0.0
    when `p` is already at or below it. The same model apply_decay uses, so a forecast date and a lapse agree by construction."""
    if p <= REFRESH_P:
        return 0.0
    interval = max(MIN_INTERVAL_DAYS, interval_days)
    return interval * log((REFRESH_P - PRIOR) / (p - PRIOR)) / log(rate)


def no_evidence_interval():
    """(low, high) of the ability posterior with no graded answer at all (the flat prior's CREDIBLE_LEVEL interval): what the model can say about a concept whose evidence has been entirely forgotten."""
    if not _NO_EVIDENCE:
        prior = ability_posterior([])
        _NO_EVIDENCE.append((prior["low"], prior["high"]))
    return _NO_EVIDENCE[0]


_NO_EVIDENCE: list[tuple[float, float]] = []


def decayed_interval(low, high, p, kept):
    """The credible interval `low`..`high` of the last graded answer after forgetting, where `kept` is the retention factor (1.0 at once, falling toward 0) and `p` the decayed estimate. Forgetting is a loss of
    information, so the interval never narrows: it is the hull of the interval at the last answer and the retention-weighted mix of that interval with the no-evidence interval (no_evidence_interval), widened if
    needed to hold `p`. At kept = 1 it is the last answer's interval; as kept falls toward 0 it grows to cover the no-evidence interval (the old rule decayed both ends toward PRIOR, so a year later the interval
    had collapsed to a point: more certainty from less evidence). A reasoned heuristic, like `decay`, not fitted to learners."""
    kept = min(max(kept, 0.0), 1.0)
    prior_low, prior_high = no_evidence_interval()
    new_low = min(low, kept * low + (1 - kept) * prior_low, p)
    new_high = max(high, kept * high + (1 - kept) * prior_high, p)
    return round(new_low, 3), round(new_high, 3)


def apply_decay(result, days, interval_days, rate=RETENTION_AT_INTERVAL):
    """The estimate `result` (from estimate / estimate_entries) after `days` without new graded evidence, with `interval_days` as the review interval. p decays toward PRIOR (see decay) and the interval widens (see decayed_interval); the
    estimate at the last answer is kept as `p_at_last_answer`. A concept that was mastered at its last answer stays mastered while its decayed probability is at least REFRESH_P (0.80); below that `lapsed` is True,
    `mastered` is False and `reason` says how far it fell: it needs a refresh, which new graded answers give (they restart the clock and re-enter the estimate). A reasoned heuristic, NOT a forgetting curve validated on learners: `rate` is the default 0.90 unless `learner_retention` has estimated the learner's own from their re-answered questions (bounded, shrunk toward 0.90, only with enough evidence)."""
    if result is None:
        return None
    p = round(decay(result["p"], days, interval_days, rate), 3)
    low, high = decayed_interval(result["low"], result["high"], p, retention(days, interval_days, rate))
    knows = round(decay(result.get("p_knows", result["p"]), days, interval_days, rate), 3)
    lapsed = bool(result["mastered"]) and knows < REFRESH_P
    out = {**result, "p": p, "low": low, "high": high, "p_knows": knows, "p_at_last_answer": result.get("p_knows", result["p"]), "retention": round(retention(days, interval_days, rate), 3), "retention_rate": round(rate, 3), "days_since_evidence": round(max(0.0, days), 1),
           "interval_days": round(max(MIN_INTERVAL_DAYS, interval_days), 1), "lapsed": lapsed, "mastered": bool(result["mastered"]) and not lapsed}
    if lapsed:
        out["reason"] = (f"it was {result.get('p_knows', result['p']):.2f} at the last graded answer {days:.0f} days ago and the model puts it at {knows:.2f} now (assumed {round(rate * 100)}% retained after each {out['interval_days']:.0f}-day "
                         f"review interval; mastery lapses below {REFRESH_P:.2f}): answer a few questions again to confirm it")
    return out
