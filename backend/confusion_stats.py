"""Is a learner's pattern of wrong picks a confusion, or what guessing would produce?

A wrong answer to a question of concept A that picks an option traced to concept B (diagnostic.option_origin) counts toward the pair (A, B). The old rule called a pair a recurring confusion from two such
picks. But a question's wrong options often come from one or two neighbouring concepts, so a learner who simply guesses picks them all the time: on simulated guessers the old rule flagged Stochastic
Processes 67% of the time, Graphs 39%, Optimization and Neural Networks 31% (mean over concepts 8.7%).

The test here: under guessing, each wrong answer to question q picks each of q's wrong options equally often, so it picks a B option with probability share_B(q) (the share of q's wrong options traced to
B). The number of B picks among the learner's wrong answers to A's questions is then a sum of binomials; the one-sided exact p-value is P(at least the observed picks). A pair is a RECURRING confusion
when it has at least RECURRING picks and that p-value is at most ALPHA divided by the number of concepts A's wrong options are traced to (Bonferroni over the pairs one concept can form), so a guesser
is flagged on a concept at most ALPHA of the time. Pairs with RECURRING picks that do not pass are reported as POSSIBLE confusions. A question where B was picked but whose current options hold no B
option (the bank changed since) is assumed to have shown one, the conservative choice. These are statements about consistency with guessing, NOT a validated diagnosis of misconceptions."""
from functools import lru_cache

ALPHA = 0.05
RECURRING = 2  # never fewer picks than this, whatever the test says: one slip is not a pattern


@lru_cache(maxsize=4096)
def _wrong_origins(question_id):
    """The origin concept (or None) of each wrong option of `question_id` as served (diagnostic.options_for); () for an id that is not a question."""
    from backend.tutor import diagnostic, quiz_session

    try:
        concept, _number, item = quiz_session._lookup(question_id)
        options = diagnostic.options_for(question_id)
    except Exception:  # an unknown or retired question has no options to compare with
        return ()
    return tuple(diagnostic.option_origin(text, concept) for text in options if text != item["answer"])


def share(question_id, other, picked=False):
    """The probability that a guess among the wrong options of `question_id` picks one traced to `other`. `picked` (B was picked on this question) floors it at one option's share."""
    origins = _wrong_origins(question_id)
    if not origins:
        return 1.0 / 3 if picked else 0.0
    found = sum(1 for origin in origins if origin == other) / len(origins)
    return max(found, 1.0 / len(origins)) if picked else found


def origins_of(question_ids):
    """The concepts the wrong options of these questions are traced to (the pairs a concept can form)."""
    return {origin for identifier in question_ids for origin in _wrong_origins(identifier) if origin}


def tail(trials, observed):
    """P(X >= observed) for X the sum of independent Binomial(n, p) over `trials` [(n, p)], exactly (dynamic programming over the count)."""
    if observed <= 0:
        return 1.0
    distribution = [1.0]
    for n, p in trials:
        p = min(max(p, 0.0), 1.0)
        for _ in range(int(n)):
            step = [0.0] * (len(distribution) + 1)
            for k, mass in enumerate(distribution):
                step[k] += mass * (1 - p)
                step[k + 1] += mass * p
            distribution = step
    return min(1.0, max(0.0, sum(distribution[observed:])))


def assess(other, wrong_by_question, picks_by_question, comparisons=1):
    """{"count", "expected", "p_value", "threshold", "status"} for the pair (concept, `other`): `wrong_by_question` {question id: wrong answers}, `picks_by_question` {question id: picks of `other`},
    `comparisons` the number of pairs the concept can form (the Bonferroni divisor). status is "recurring", "possible" (enough picks, not beyond guessing) or None (fewer than RECURRING picks)."""
    count = sum(picks_by_question.values())
    trials = [(max(n, picks_by_question.get(q, 0)), share(q, other, picks_by_question.get(q, 0) > 0)) for q, n in wrong_by_question.items()]
    trials += [(n, share(q, other, True)) for q, n in picks_by_question.items() if q not in wrong_by_question]
    expected = sum(n * p for n, p in trials)
    p_value = tail(trials, count)
    threshold = ALPHA / max(1, comparisons)
    status = None if count < RECURRING else "recurring" if p_value <= threshold else "possible"
    return {"count": count, "expected": round(expected, 2), "p_value": round(p_value, 4), "threshold": round(threshold, 4), "status": status}
