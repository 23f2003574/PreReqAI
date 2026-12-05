"""Simulated learners answering the diagnostic, to compare the question-selection policies (backend/tutor/quiz_session.next_question).

A learner has six concepts of one paper, each known or not, with the prerequisite dependencies among them enforced (a concept is known only if the concepts it builds on are). Known concepts are answered correctly 95 percent of the time, unknown ones 25 percent (a guess).
Answers are given one a day. A concept is DECIDED, for good, the first time its mastery estimate says mastered, or clearly not known (at most 0.15 after 4 answers), or a concept it builds on is clearly not known (it cannot be mastered yet). The run ends when every concept is decided; the
number of answers it took is the measure. The old policy (the least practised concept, then fewest "knew", then name) is kept here as `legacy_policy` for the comparison. This is a simulation with its own assumptions (the dependency is enforced, answer chances are fixed): it measures the
policy's design, not real learners."""
from typing import Any
import random
from datetime import datetime, timedelta, timezone
from statistics import median
from types import SimpleNamespace

from backend.tutor import quiz_session
from backend.tutor.quiz_session import ASKABLE, question_id

CONCEPTS = ["Transformer", "Large Language Model", "Chain-of-Thought", "Self-Attention", "Multi-Head Attention", "Softmax"]
START = datetime(2026, 11, 1, 9, tzinfo=timezone.utc)
KNOWN_RIGHT, UNKNOWN_RIGHT, CAP = 0.95, 0.25, 150


def _session(seed=None):
    session = SimpleNamespace(quiz_attempts=[], quiz_pending={}, paper=SimpleNamespace(concepts=[SimpleNamespace(name=n) for n in CONCEPTS]))
    if seed is not None:
        session.selection_seed = seed
    return session


def legacy_policy(session):
    """The concept the earlier policy chose: the fewest attempts, then the fewest "knew", then the name; and its least-asked question."""
    progress = {entry["concept"]: entry for entry in quiz_session.progress(session)["concepts"]}
    chosen = min(CONCEPTS, key=lambda name: (progress.get(name, {}).get("attempts", 0), progress.get(name, {}).get("knew", 0), name))
    taken: dict[str, Any] = {}
    for attempt in session.quiz_attempts:
        taken[attempt["question_id"]] = taken.get(attempt["question_id"], 0) + 1
    last = session.quiz_attempts[-1]["question_id"] if session.quiz_attempts else None
    number = min(range(1, len(ASKABLE[chosen]) + 1), key=lambda n: (taken.get(question_id(chosen, n), 0), question_id(chosen, n) == last, n))
    return question_id(chosen, number)


def _knowledge(rng):
    from backend.prerequisites.prerequisite_learning_planner import PrerequisiteLearningPlanner as Planner

    needs = Planner._needs()
    known: dict[str, Any] = {}
    for name in CONCEPTS:  # the order of CONCEPTS lists the foundations first, so a concept's prerequisites are decided before it
        base = rng.random() < 0.55
        known[name] = base and all(known.get(n, True) for n in Planner._closure(name, needs) if n in CONCEPTS)
    return known


def _latch(session, latched, propagate=False):
    """Records each concept the first time it is decided (its verdict: mastered or not) and returns whether every concept has been decided at some point: a decision, once reached, is not taken back by a later slip."""
    needs = quiz_session._needs_first(CONCEPTS)
    estimates = {name: quiz_session._estimate(session, name) for name in CONCEPTS}
    failed = {n for n in CONCEPTS if estimates[n] is not None and not estimates[n]["mastered"] and quiz_session._settled(estimates[n])}
    implied = quiz_session._implied(estimates, CONCEPTS, needs) if propagate else {}
    for name in CONCEPTS:
        if name in latched:
            continue
        if name in implied:
            latched[name] = True  # likely known, from a mastered dependent (labelled inferred, never "mastered"): not probed
        elif quiz_session._settled(estimates[name]):
            latched[name] = bool(estimates[name]["mastered"])
        elif any(m in failed for m in needs[name]):
            latched[name] = False
    return len(latched) == len(CONCEPTS), estimates


def run_learner(policy, seed):
    """(answers taken until every concept was decided, [concepts decided wrongly], repeats while an unasked question of an undecided concept existed)."""
    rng = random.Random(seed)
    known = _knowledge(rng)
    session = _session(seed)
    repeats = 0
    latched: dict[str, Any] = {}
    previous, quiz_session.PROPAGATE = quiz_session.PROPAGATE, policy == "graph"
    try:
        return _run(policy, rng, known, session, repeats, latched)
    finally:
        quiz_session.PROPAGATE = previous


def _run(policy, rng, known, session, repeats, latched):
    for number in range(CAP):
        done, estimates = _latch(session, latched, propagate=policy == "graph")
        if done:
            break
        if policy == "legacy":
            identifier = legacy_policy(session)
        else:
            identifier = quiz_session.next_question(session)["question_id"]
            session.quiz_pending.pop(identifier, None)
        concept = identifier.rpartition(":")[0]
        asked = {a["question_id"] for a in session.quiz_attempts}
        repeats += identifier in asked and any(question_id(c, n) not in asked for c in CONCEPTS if not quiz_session._settled(estimates[c]) for n in range(1, len(ASKABLE[c]) + 1))
        correct = rng.random() < (KNOWN_RIGHT if known[concept] else UNKNOWN_RIGHT)
        session.quiz_attempts.append({"question_id": identifier, "concept": concept, "outcome": "knew" if correct else "missed", "graded": True, "correct": correct, "confidence": "medium",
                                      "at": (START + timedelta(days=number)).strftime("%Y-%m-%dT%H:%M:%SZ")})
    wrong = [n for n, verdict in latched.items() if verdict != known[n]]
    return len(session.quiz_attempts), wrong, repeats


def evaluate(learners=100, seed=2026):
    """{"learners", "legacy_median_answers", "median_answers", "reduction", "wrong_decisions_legacy", "wrong_decisions", "repeats"}: the median number of answers to decide every concept under each policy, and how often a decision contradicted the learner's real knowledge."""
    legacy = [run_learner("legacy", seed + i) for i in range(learners)]
    new = [run_learner("new", seed + i) for i in range(learners)]
    old_median, new_median = median(r[0] for r in legacy), median(r[0] for r in new)
    return {"learners": learners, "legacy_median_answers": old_median, "median_answers": new_median, "reduction": round(1 - new_median / old_median, 3) if old_median else 0.0,
            "wrong_decisions_legacy": sum(len(r[1]) for r in legacy), "wrong_decisions": sum(len(r[1]) for r in new), "repeats": sum(r[2] for r in new)}


def evaluate_graph(learners=100, seed=2026):
    """The diagnostic without and with evidence along the prerequisite graph (backend/mastery_graph.py), on the same simulated learners: the median answers to decide every concept, the concepts decided wrongly and the false 'known'
    verdicts. SYNTHETIC AND CIRCULAR: the simulated learners know a concept only if they know what it builds on, which is the very assumption the propagation uses, so the reduction shows what the rule can save when its assumption
    holds and says nothing about real learners. The six concepts hold one chain of two prerequisites (Chain-of-Thought needs Large Language Model and Transformer): little structure for the rule to use. Measured: no saving (1% at best)."""
    flat = [run_learner("new", seed + i) for i in range(learners)]
    graph = [run_learner("graph", seed + i) for i in range(learners)]
    flat_median, graph_median = median(r[0] for r in flat), median(r[0] for r in graph)
    return {"learners": learners, "median_answers_without": flat_median, "median_answers_with": graph_median, "reduction": round(1 - graph_median / flat_median, 3) if flat_median else 0.0,
            "wrong_decisions_without": sum(len(r[1]) for r in flat), "wrong_decisions_with": sum(len(r[1]) for r in graph), "synthetic": True, "circular": True}
