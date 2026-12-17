"""The interactive quiz: one question at a time without its answer, an explicit reveal, a recorded outcome (knew / missed) and a per-concept
mastery summary, all kept on the learning session. Deterministic: the next question depends only on the session's own attempts. The
text-based quiz of the tutor ("Quiz me on Softmax") is separate and unchanged."""

from typing import Any
import re

from backend.tutor import provenance

from .math_quiz import MATH_QUIZ
from .quiz_bank import QUIZ_BANK, QUIZ_EXPLANATIONS, SUBJECT_QUIZ_BANK

ASKABLE = {**QUIZ_BANK, **SUBJECT_QUIZ_BANK, **MATH_QUIZ}  # questions that can be served by name; the default pick still uses QUIZ_BANK (paper concepts) only

OUTCOMES = ("knew", "missed")
MASTERY_STREAK = 2  # this many "knew" in a row, most recent last, is "mastered" ...
MASTERY_DISTINCT = 2  # ... when that run covers at least this many different questions: repeating one question is practice, not mastery


class QuizError(Exception):
    """A request the quiz cannot honour: `kind` is "unsupported" (a concept without questions), "unknown" (a question id that does not
    exist), "state" (the question was not served, or its outcome is already recorded) or "outcome" (not knew/missed)."""

    def __init__(self, kind, message, hint=""):
        super().__init__(message)
        self.kind, self.hint = kind, hint


def _key(name):
    return re.sub(r"[\s_\-]+", " ", str(name)).strip().lower()


def question_id(concept, number):
    return f"{concept}:{number}"


def _lookup(identifier):
    """(concept, number, item) for a question id such as "Softmax:2"; QuizError("unknown") for anything else."""
    concept, _, number = str(identifier).rpartition(":")
    if concept in ASKABLE and re.fullmatch(r"[0-9]+", number) and 1 <= int(number) <= len(ASKABLE[concept]):
        return concept, int(number), ASKABLE[concept][int(number) - 1]
    raise QuizError("unknown", f"There is no quiz question {identifier!r}.",
                    "Use the question_id from GET /quiz/question; ids look like 'Softmax:1'.")


NON_CONCEPT_EVIDENCE = ("recognition", "reading")  # paper_quiz.EVIDENCE_CLASS values: answers kept in the session that say nothing about the concept they are filed under


def _attempts(session):
    """The session's answers that are evidence about a concept: answers of a NON_CONCEPT_EVIDENCE class (an equation's subject recognised) are left out of progress and suggestions."""
    return [a for a in getattr(session, "quiz_attempts", []) if a.get("evidence") not in NON_CONCEPT_EVIDENCE]


def _paper_topics(session):
    return [concept.name for concept in getattr(getattr(session, "paper", None), "concepts", []) if concept.name in QUIZ_BANK]


SETTLED_LOW_P, SETTLED_MIN_ANSWERS = 0.15, 4  # a concept the learner clearly does not know yet (estimate at most this after this many answers) is settled too: asking more would only repeat the bad news


def _estimate(session, name):
    """The mastery estimate (backend/mastery_model.py) from the session's graded answers to a concept, None when there are none."""
    from backend import mastery_model

    return mastery_model.estimate_attempts([a for a in _attempts(session) if a.get("concept") == name])


def _settled(estimate):
    return estimate is not None and (estimate["mastered"] or (estimate["answers"] >= SETTLED_MIN_ANSWERS and estimate.get("p_knows", estimate["p"]) <= SETTLED_LOW_P))


def _wanted_level(estimate):
    """The difficulty most informative for what is known so far: Easy for a learner who looks weak, Hard for one who looks strong, Medium otherwise and without any answer."""
    if estimate is None:
        return "Medium"
    return "Easy" if estimate.get("p_knows", estimate["p"]) < 0.4 else "Hard" if estimate.get("p_knows", estimate["p"]) > 0.7 else "Medium"


def _information(estimate):
    """The expected information of one more answer: the binary entropy of the chance it is right, from the estimate (a concept with no answers is the most uncertain, 1.0)."""
    from math import log2

    if estimate is None:
        return 1.0
    from backend import mastery_model

    q = estimate.get("p_knows", estimate["p"]) * (1 - mastery_model.SLIP["medium"]) + (1 - estimate.get("p_knows", estimate["p"])) * mastery_model.GUESS["medium"]
    return -(q * log2(q) + (1 - q) * log2(1 - q))


def _needs_first(topics):
    """{concept: [the other candidate concepts it builds on, through the prerequisite rules]}: only dependencies among the candidates matter."""
    from backend.prerequisites.prerequisite_learning_planner import PrerequisiteLearningPlanner as Planner

    needs = Planner._needs()
    return {name: sorted(Planner._closure(name, needs) & set(topics)) for name in topics}


PROPAGATE = False  # evidence along the prerequisite graph in the choice of the next question (backend/mastery_graph.py): a concept a mastered dependent builds on is likely known and is not probed. OFF: on the simulated learners it saved no questions and decided some concepts wrongly (prereqai_eval/selection_sim.evaluate_graph)


def _implied(estimates, topics, needs):
    """The concepts that need no question because a concept that builds on them is mastered (labelled inferred, never mastered itself); empty when PROPAGATE is off."""
    if not PROPAGATE:
        return {}
    from backend import mastery_graph

    return mastery_graph.implied_known({name: estimates[name] for name in topics}, {dependent: needs[dependent] for dependent in topics})


def _most_informative(session, topics, taken):
    """`topics` ordered best first: settled concepts (mastered, or clearly not known) last, concepts whose prerequisites among the candidates are still unsettled behind those whose are settled, then by the expected information of one more
    answer (the entropy of the predicted result), then least practised, then by name; `session.selection_seed` (when set) breaks exact ties reproducibly instead of by name. A concept with no unasked question left is tried after those that have one, so no question repeats while an unasked one of an unsettled concept remains."""
    import random

    estimates = {name: _estimate(session, name) for name in topics}
    needs = _needs_first(topics)
    implied = _implied(estimates, topics, needs)
    unsettled = {name for name in topics if not _settled(estimates[name]) and name not in implied}
    seed = getattr(session, "selection_seed", None)
    noise = random.Random(seed) if seed is not None else None
    tie = {name: (noise.random() if noise else 0.0) for name in sorted(topics)}
    fresh = {name: any(taken.get(question_id(name, n), 0) == 0 for n in range(1, len(ASKABLE[name]) + 1)) for name in topics}

    failed = {name for name in topics if estimates[name] is not None and not estimates[name]["mastered"] and _settled(estimates[name])}  # clearly not known yet

    def key(name):
        waiting = any(name in needs[other] for other in unsettled if other != name) if PROPAGATE else any(need in unsettled for need in needs[name])  # a prerequisite still to be probed comes first; with PROPAGATE the concepts that build on others come first, since a mastered one implies what it builds on
        deferred = any(need in failed for need in needs[name])  # a prerequisite the learner clearly lacks: its dependents cannot be mastered yet, so they are not probed until it is
        attempts = sum(1 for a in _attempts(session) if a.get("concept") == name)
        return (name not in unsettled or deferred, not fresh[name], waiting, -round(_information(estimates[name]), 6), attempts, tie[name], name)

    return sorted(topics, key=key)


def next_question(session, concept=None):
    """Serve one question without its answer. With a concept: its least-practised question (ties: the first). Without: among the paper's
    concepts with questions, the one with the lowest mastery (least attempted, then fewest "knew"), then by name. Marks it as served."""
    if concept is not None:
        named = {_key(name): name for name in ASKABLE}.get(_key(concept))
        if named is None:
            raise QuizError("unsupported", f"PreReqAI has no practice questions for {concept!r}.",
                            "Name a concept with questions, for example one listed in the session's concepts.")
        topics = [named]
    else:
        topics = _paper_topics(session)
        if not topics:
            raise QuizError("unsupported", "None of this paper's concepts has practice questions.", "Try the text quiz or another paper.")
    taken: dict[str, Any] = {}
    for attempt in _attempts(session):
        taken[attempt["question_id"]] = taken.get(attempt["question_id"], 0) + 1
    if concept is None:
        topics = _most_informative(session, topics, taken)
    chosen = topics[0]
    last = _attempts(session)[-1]["question_id"] if _attempts(session) else None  # the question answered last is not served again while another exists
    estimate = _estimate(session, chosen)
    wanted = _wanted_level(estimate) if estimate is not None else None  # with no answer yet the questions go in their order (Easy, usually, first)
    number = min(range(1, len(ASKABLE[chosen]) + 1), key=lambda n: (taken.get(question_id(chosen, n), 0), question_id(chosen, n) == last, ASKABLE[chosen][n - 1]["difficulty"] != wanted, n))
    identifier = question_id(chosen, number)
    session.quiz_pending[identifier] = session.quiz_pending.get(identifier) or {"revealed": False}
    item = ASKABLE[chosen][number - 1]
    return {"question_id": identifier, "concept": chosen, "difficulty": item["difficulty"], "question": item["question"],
            "number": number, "of": len(ASKABLE[chosen]), "provenance": provenance.bank()}  # which of the concept's questions this is, and how many it has


def reveal(session, identifier):
    """The answer to a question that was served; remembered so the outcome can be recorded after it."""
    concept, number, item = _lookup(identifier)
    identifier = question_id(concept, number)  # "Softmax:01" is the question "Softmax:1", never a second one
    if identifier not in session.quiz_pending:
        raise QuizError("state", f"Question {identifier!r} has not been asked in this session (or its outcome is already recorded).",
                        "Request a question with GET /quiz/question first.")
    session.quiz_pending[identifier]["revealed"] = True
    revealed = {"question_id": identifier, "answer": item["answer"]}
    explanation = QUIZ_EXPLANATIONS.get((concept, item["question"]))
    if explanation:  # only the newer questions carry one
        revealed["explanation"] = explanation
    return revealed


def record(session, identifier, outcome):
    """Record `knew` or `missed` for a served question, once: the question is then no longer pending, so a repeated submission is refused
    instead of counted twice."""
    concept, number, _ = _lookup(identifier)
    identifier = question_id(concept, number)  # one identity per question, however the id was written
    if outcome not in OUTCOMES:
        raise QuizError("outcome", f"outcome must be 'knew' or 'missed', not {outcome!r}.", "Send {\"outcome\": \"knew\"} or {\"outcome\": \"missed\"}.")
    if identifier not in session.quiz_pending:
        raise QuizError("state", f"No outcome is awaited for {identifier!r}: it was not asked, or its outcome is already recorded.",
                        "Request a question with GET /quiz/question; each question is answered once.")
    revealed = session.quiz_pending.pop(identifier)["revealed"]
    session.quiz_attempts.append({"question_id": identifier, "concept": concept, "outcome": outcome, "revealed": revealed})
    return progress(session)


def progress(session):
    """{"attempts", "concepts": [...]} for the concepts attempted so far, by name. Each row counts every answer (attempts, knew, missed) but rates mastery only from ASSESSED answers (graded by the
    system, never revealed first), through the same estimate the learner profile and the adaptive plan use (mastery_model.estimate_attempts): p_mastery with its interval mastery_low..mastery_high,
    `mastery` (the same p, None when nothing was assessed) and `reason`. Self-reported outcomes ("knew"/"missed" after a reveal or without a check) are counted in `self_reported` and never enter the
    estimate. status: "mastered" when the estimate says so; "needs_practice" when the latest assessed answer was wrong; "progressing" otherwise; "self_reported" when the concept has no assessed answer."""
    from backend import mastery_model

    by_concept: dict[str, Any] = {}
    for attempt in _attempts(session):
        by_concept.setdefault(attempt["concept"], []).append(attempt)
    concepts = []
    for name in sorted(by_concept):
        rows = by_concept[name]
        graded = [a for a in rows if a.get("graded") and not a.get("revealed")]
        knew = sum(a["outcome"] == "knew" for a in rows)
        revealed = sum(bool(a.get("revealed")) for a in rows)
        rapid = sum(a.get("evidence") == "rapid" for a in rows)  # answered too fast to count (mastery_model.rapid_guess): neither assessed nor self-reported
        estimate = mastery_model.estimate_attempts([a for a in rows if a.get("graded") or a.get("evidence") == "rapid"]) if graded else None
        only_rapid = not graded and rapid and len(rows) - revealed - rapid <= 0  # every independent answer was a rapid guess: nothing was self-reported
        if estimate is None:
            status = "not_assessed" if only_rapid else "self_reported"  # recorded, but nothing here was checked by the system: it demonstrates nothing
        elif estimate["mastered"]:
            status = "mastered"
        else:
            status = "progressing" if graded[-1]["correct"] else "needs_practice"
        concepts.append({
            "concept": name, "attempts": len(rows), "knew": knew, "missed": len(rows) - knew, "graded_attempts": len(graded), "graded_correct": sum(bool(a["correct"]) for a in graded),
            "self_reported": len(rows) - len(graded) - rapid, "rapid_guesses": rapid, "independent_attempts": len(rows) - revealed, "revealed_attempts": revealed,
            "mastery": estimate["p"] if estimate else None, "p_mastery": estimate["p"] if estimate else None, "mastery_low": estimate["low"] if estimate else None,
            "mastery_high": estimate["high"] if estimate else None, "status": status,
            "reason": estimate["reason"] if estimate else ("No assessed answer yet." if only_rapid else "No assessed answer yet: self-reported outcomes are recorded but not counted as evidence.") + (f" {rapid} answer{'s' if rapid != 1 else ''} came in under {mastery_model.RAPID_GUESS_SECONDS:g} seconds and {'were' if rapid != 1 else 'was'} left out as rapid guesses (a provisional threshold)." if rapid else ""),
        })
    return {"attempts": len(_attempts(session)), "concepts": concepts}


# A "you may already know this" suggestion is evidence, not a verdict: it is offered only for a planned, unstudied concept that progress() rates "mastered", i.e. the mastery model's own verdict
# on the session's ASSESSED answers (enough answers, at least two different questions, a high lower bound; spaced when the answers are timed). Self-reported outcomes never produce one. The learner always
# decides: nothing is marked known here; the page offers the existing /known endpoint. The thresholds below are kept for the question-bank depth checks (each concept needs enough distinct questions).
SUGGEST_MIN_ATTEMPTS = 3
SUGGEST_MIN_SHARE = 0.75
SUGGEST_MIN_DISTINCT = 2


def distinct_knew(session, concept):
    """How many different questions of `concept` the learner answered "knew" (a repeated question counts once)."""
    return len({a["question_id"] for a in _attempts(session) if a["concept"] == concept and a["outcome"] == "knew" and not a.get("revealed")})


def known_suggestions(session, mastered=None, dismissed=()):
    """[{concept, attempts, knew, mastery, distinct_questions, reason}] for the planned, unstudied subjects whose quiz results meet the thresholds above,
    by concept name, one entry each. A concept the learner already knows is not in the plan, so it is never suggested again; neither is a studied one.
    `mastered` (optional) is the learner profile's persisted mastery, {concept: {questions, attempts, knew, last_seen}} (learner_profile.mastered): a planned concept the learner mastered in
    an earlier session or paper is offered too, with the reason saying so. `dismissed` are concepts the learner has said no to for this session. Reads the quiz attempts only: scores,
    mastery and the plan are not changed."""
    paper = getattr(session, "paper", None)
    planned = {item.concept for item in getattr(paper, "study_progress", []) if not item.completed}
    found = []
    for entry in progress(session)["concepts"]:
        name = entry["concept"]
        if name in planned and entry["status"] == "mastered":
            distinct = len({a["question_id"] for a in _attempts(session) if a["concept"] == name and a.get("graded") and not a.get("revealed") and a.get("correct")})
            found.append({"concept": name, "attempts": entry["graded_attempts"], "knew": entry["graded_correct"], "mastery": entry["p_mastery"], "mastery_low": entry["mastery_low"],
                          "distinct_questions": distinct, "source": "session",
                          "reason": f"You answered {entry['graded_correct']} of {entry['graded_attempts']} checked {name} questions correctly across {distinct} different questions; "
                                    f"the mastery estimate is {entry['p_mastery']:.0%} (at least {entry['mastery_low']:.0%})."})
    for name, info in sorted((mastered or {}).items()):
        if name in planned and name not in {item["concept"] for item in found}:
            found.append({"concept": name, "attempts": info["attempts"], "knew": info["knew"], "mastery": round(info["knew"] / max(1, info["attempts"]), 2),
                          "distinct_questions": info["questions"], "source": "profile",
                          "reason": f"In earlier sessions you answered {info['knew']} of your {info['attempts']} {name} questions correctly across {info['questions']} different questions "
                                    f"(last on {str(info['last_seen'])[:10]}), and your learner profile rates it mastered."})
    return [item for item in found if item["concept"] not in set(dismissed)]


def topics(session):
    """[{concept, kind, questions}]: what the learner can be quizzed on in this session, so a page offers only topics that have questions. "paper": a
    detected concept with questions; "prerequisite": a subject or concept in the study plan with questions (a known concept has left the plan). One
    entry per name, paper concepts first. Any other name is refused by next_question as before."""
    paper = getattr(session, "paper", None)
    found = [{"concept": name, "kind": "paper", "questions": len(ASKABLE[name])} for name in dict.fromkeys(_paper_topics(session))]
    for item in getattr(paper, "study_progress", []):
        if item.concept in ASKABLE and all(entry["concept"] != item.concept for entry in found):
            found.append({"concept": item.concept, "kind": "prerequisite", "questions": len(ASKABLE[item.concept])})
    return found


def pending(session):
    """The questions served but not yet answered (no answers): [{question_id, concept, difficulty, question, revealed}], so a reloaded page can continue."""
    found = []
    for identifier, state in getattr(session, "quiz_pending", {}).items():
        try:
            concept, _, item = _lookup(identifier)
        except QuizError:
            continue
        found.append({"question_id": identifier, "concept": concept, "difficulty": item["difficulty"], "question": item["question"],
                      "revealed": bool(state.get("revealed"))})
    return found
