"""Objectively graded diagnostic questions: the same practice questions as the quiz, answered by picking one of four options instead of grading oneself.

A question's options are its correct answer and three answers to OTHER concepts' questions of the same bank (never the same text), put in an order fixed by the question id, so the
learner sees the same options on every request and the system can check the choice itself. The learner also says how sure they are (low, medium, high). The result records
`graded: True`, `correct` and `confidence` separately, and stores the outcome as knew/missed so existing progress and spaced review keep working. Confidence matters twice: a wrong answer given
with high confidence is counted (an overconfident learner is not rated mastered, see learner_profile.mastery) and the response tells the learner when their confidence and accuracy disagree.
Self-grading stays available (quiz/outcome) as a supplementary signal; it never establishes mastery."""
from typing import Any
import functools
import hashlib
import time

from backend import mastery_model, spaced_review
from . import misconceptions, quiz_session
from .quiz_session import ASKABLE, QuizError, question_id

CONFIDENCE = ("low", "medium", "high")
OPTIONS = 4


def _rank(identifier, text):
    return hashlib.sha256(f"{identifier}|{text}".encode("utf-8")).hexdigest()


def _norm(text):
    return " ".join(str(text).lower().split())


def _siblings(concept):
    """Concepts the prerequisite graph puts next to `concept`: its prerequisites, the concepts that need it and those that share a prerequisite with it, sorted."""
    from .math_quiz import MATH_SUBJECT

    if concept in MATH_SUBJECT:  # a mathematical subtopic: its neighbours are the other subtopics of the same subject and the subject's own questions
        return sorted({name for name, subject in MATH_SUBJECT.items() if subject == MATH_SUBJECT[concept] and name != concept} | {MATH_SUBJECT[concept]})
    from backend.prerequisites.prerequisite_detector import PrerequisiteDetector

    rules = PrerequisiteDetector.PREREQUISITE_RULES
    own = set(rules.get(concept, ()))
    return sorted({*own, *(name for name, needs in rules.items() if concept in needs), *(name for name, needs in rules.items() if name != concept and own & set(needs))} - {concept})


def linked_misconceptions(concept, number, usable=lambda text: True):
    """The misconception text question `number` of `concept` offers first, so that the learner's choice can be DIAGNOSED: the concept's records are dealt round-robin to its questions (question n gets record n, wrapping
    round), so every record is offered by some question whenever the concept has no more records than questions (it used to depend on which texts a length-and-hash ordering happened to pick, which left 47 of 233
    records unreachable). [] when the concept has no usable record."""
    from .misconception_registry import COMMON_MISCONCEPTIONS

    texts = [t for t in COMMON_MISCONCEPTIONS.get(concept, []) if usable(t)]
    return [texts[(number - 1) % len(texts)]] if texts else []


def _math_names():
    from .math_quiz import MATH_SUBJECT

    return MATH_SUBJECT


def distractor_pool(identifier):
    """(related, unrelated, correct): the candidate wrong answers of a question, each tier ordered so that texts close to the correct one in length come first (then by a hash of the question id, so
    the order is fixed). related: the misconception records of the concept (the one linked to this question first), then those of its siblings in the prerequisite graph; unrelated:
    the misconception records of other concepts (false statements a learner can rule out without knowing the concept). Another question's keyed answer is a true statement and is never a distractor of a concept question (mathematical questions keep their other problems' values). A candidate equal to, containing or contained in the correct answer is never used."""
    concept, number, item = quiz_session._lookup(identifier)
    identifier, correct = question_id(concept, number), item["answer"]
    from .misconception_registry import COMMON_MISCONCEPTIONS

    def usable(text):
        low, mine = _norm(text), _norm(correct)
        return bool(low) and low != mine and low not in mine and mine not in low

    def ordered(texts):
        unique = list(dict.fromkeys(t for t in texts if usable(t)))
        return sorted(unique, key=lambda t: (abs(len(t) - len(correct)) // 12, _rank(identifier, t)))

    linked = linked_misconceptions(concept, number, usable)
    if concept.startswith("Math: ") or concept in _math_names():  # a mathematical question's other answers are other problems' values (wrong here, not claims about the subject): unchanged
        same = [q["answer"] for q in ASKABLE.get(concept, []) if q is not item]
        sibling = [q["answer"] for name in _siblings(concept) for q in ASKABLE.get(name, [])]
        related = list(dict.fromkeys([*linked, *ordered(same), *ordered(COMMON_MISCONCEPTIONS.get(concept, [])), *ordered(sibling)]))
        other = [q["answer"] for name, items in ASKABLE.items() if name != concept for q in items if len(q["answer"]) <= 2 * max(len(correct), 40)]
        return related, [t for t in ordered(other) if t not in related], correct
    # a concept question's wrong options are misconception records (statements that are false), never another question's keyed answer, which is a true statement
    keyed = {_norm(q["answer"]) for items in ASKABLE.values() for q in items}
    fresh = lambda texts: ordered(t for t in texts if _norm(t) not in keyed)  # noqa: E731
    own = fresh(COMMON_MISCONCEPTIONS.get(concept, []))
    ranked = _foreign_ranked(concept, item, [t for t in fresh(t for name, texts in sorted(COMMON_MISCONCEPTIONS.items()) if name != concept for t in texts) if len(t) <= 2 * max(len(correct), 40)])
    related = list(dict.fromkeys([*linked, *own, *(t for t, close in ranked if close)]))
    return related, [t for t, close in ranked if not close and t not in related], correct


@functools.lru_cache(maxsize=4096)
def _topic(text):
    """The content terms of a text, as five-letter stems (model, models and modelling are one topic word)."""
    from backend.session.context_retriever import _terms

    return frozenset(term[:5] for term in _terms(text))


@functools.lru_cache(maxsize=1)
def _concept_patterns():
    from backend.concepts.concept_registry import ConceptRegistry
    from backend.evidence import _pattern

    return tuple((c.name, _pattern(c)) for c in ConceptRegistry().all())


@functools.lru_cache(maxsize=4096)
def _mentions(text):
    """The registry concepts a text names (by name or alias)."""
    return frozenset(name for name, pattern in _concept_patterns() if pattern.search(text))


def _foreign_ranked(concept, item, texts):
    """[(text, related)] for the misconception records of OTHER concepts, best wrong option first. A record of another concept is only as good a distractor as it is on the question's topic, so they are ranked by:
    1. tier: a direct prerequisite or dependent of the concept that shares a content term with the question (its stem, the answer or the concept's name); then a concept sharing a prerequisite with it and a term;
       then a direct prerequisite or dependent without a shared term; everything else after (a concept that merely shares a prerequisite, the 72 'siblings' of Transformer among them, is not close by that alone);
    2. whether the text names a concept the question does not (an option about Dropout under a question about attention is ruled out by its subject alone); within the related tiers it counts as one tier further (19 Dec 2026), so
       the reviewed concept edges, which make more concepts neighbours, do not fill the options with ones that name another concept;
    3. how many content terms it shares with the question; 4. the usual length closeness and hash, so the order is fixed.
    `related` is True for the first three tiers: they count as related distractors (see weak_distractors)."""
    from backend.prerequisites.prerequisite_detector import PrerequisiteDetector
    from .misconception_registry import COMMON_MISCONCEPTIONS

    rules = PrerequisiteDetector.PREREQUISITE_RULES
    direct = set(rules.get(concept, ())) | {name for name, needs in rules.items() if concept in needs}
    siblings = set(_siblings(concept)) - direct
    source = {_norm(t): name for name, records in COMMON_MISCONCEPTIONS.items() if name != concept for t in records}
    asked = f"{concept} {item['question']} {item['answer']}"
    topic, named = _topic(asked), _mentions(asked) | {concept}
    scored = []
    for text in texts:
        origin, shared = source.get(_norm(text)), len(topic & _topic(text))
        tier = (0 if origin in direct and shared else 1 if origin in siblings and shared else 2 if origin in direct else 3)
        off_topic = bool(_mentions(text) - named)
        scored.append(((tier == 3, tier + off_topic, off_topic, -shared, abs(len(text) - len(item["answer"])) // 12, _rank(question_id(concept, 0) + "|foreign", text)), text, tier < 3))
    return [(text, close) for _, text, close in sorted(scored)]


def options_for(identifier):
    """The four answer texts of a question in their fixed order; QuizError("unknown") for an id that is not a question. Distractors come from the same concept and its neighbours first; answers to
    unrelated concepts fill in only when fewer than three related ones exist (see `distractor_report`, `weak_distractors`)."""
    concept, number, item = quiz_session._lookup(identifier)
    identifier = question_id(concept, number)
    related, unrelated, correct = distractor_pool(identifier)
    chosen = [*related, *unrelated][:OPTIONS - 1]
    return sorted([correct, *chosen], key=lambda text: _rank("order|" + identifier, text))  # a different hash from the one that picked the distractors, or the answer would tend to come last


def order_for_attempt(identifier, attempt):
    """The options of a question in the order for its `attempt`-th serving (0 for the first, which is the fixed order of options_for): the same four texts, ordered by a hash that includes the attempt number, and never in
    the order of the serving before it, so a learner who sees a question again cannot answer it by where the right option stood."""
    base = options_for(identifier)
    if attempt <= 0:
        return base

    def arranged(number):
        return base if number <= 0 else sorted(base, key=lambda text: _rank(f"order|{identifier}|{number}", text))

    order, before = arranged(attempt), arranged(attempt - 1)
    return order if order != before else [*order[1:], order[0]]


def _times_served(session, identifier):
    return sum(1 for attempt in session.quiz_attempts if attempt.get("question_id") == identifier)


def weak_distractors(identifier):
    """True when fewer than three related distractors exist for the question, so the learner can rule some options out without knowing the concept."""
    related, _, _ = distractor_pool(identifier)
    return len(related) < OPTIONS - 1


def distractor_report():
    """{"questions", "weak": [question ids], "concepts_without_related": [concepts whose every question is weak]} over every askable question."""
    weak = []
    by_concept: dict[str, Any] = {}
    for concept, items in ASKABLE.items():
        for number in range(1, len(items) + 1):
            identifier = question_id(concept, number)
            by_concept.setdefault(concept, []).append(weak_distractors(identifier))
            if by_concept[concept][-1]:
                weak.append(identifier)
    return {"questions": sum(len(v) for v in by_concept.values()), "weak": weak, "concepts_without_related": sorted(c for c, flags in by_concept.items() if all(flags))}


def serve(session, concept=None):
    """The next question (as quiz_session.next_question picks it) with its options and no answer."""
    question = quiz_session.next_question(session, concept)
    pending = session.quiz_pending[question["question_id"]]
    if not pending.get("options"):  # a question that is served again before it is answered (a reload, a retry) keeps the order it was first shown in
        pending["options"] = order_for_attempt(question["question_id"], _times_served(session, question["question_id"]))
    pending.setdefault("served_at", time.time())  # the time of the first request: the answer's response time is measured from it
    return {**question, "options": list(pending["options"]), "weak_distractors": weak_distractors(question["question_id"]), "confidence_levels": list(CONFIDENCE), "graded": True}


def _relation(concept, other):
    """How `other` relates to `concept` in the curated prerequisite rules: "prerequisite" (concept needs other), "dependent" (other needs concept) or "unrelated"."""
    from backend.prerequisites.prerequisite_detector import PrerequisiteDetector

    rules = PrerequisiteDetector.PREREQUISITE_RULES
    if other in rules.get(concept, ()):
        return "prerequisite"
    if concept in rules.get(other, ()):
        return "dependent"
    return "unrelated"


def option_source(text, concept):
    """(concept, relation) of a wrong answer text that is another concept's keyed answer or misconception record: relation "answer" for another concept's keyed answer (a true statement
    about that concept: picking it is a confusion whatever the relation), else "prerequisite", "dependent" or "unrelated" (see _relation); None for the concept's own answers and records
    and for text of no known concept."""
    wanted = _norm(text)
    from .misconception_registry import COMMON_MISCONCEPTIONS

    for name, items in ASKABLE.items():
        if name != concept and not name.startswith("Math: ") and any(_norm(q["answer"]) == wanted for q in items):
            return name, "answer"
    for name, texts in COMMON_MISCONCEPTIONS.items():
        if name != concept and any(_norm(t) == wanted for t in texts):
            return name, _relation(concept, name)
    return None


def option_origin(text, concept):
    """The concept a learner who picks this wrong answer may be confusing with `concept`: the other concept whose keyed answer or misconception record the text is, when that concept is a
    curated prerequisite or dependent of `concept`; None otherwise. A record of an unrelated concept is a plain false statement under this question: picking it says the learner did not
    know the answer, not that they mix the two concepts up, so it is never a confusion (14 Dec 2026: 426 of 1,125 wrong options were such records and every pick counted as a confusion)."""
    source = option_source(text, concept)
    return source[0] if source and source[1] != "unrelated" else None


def choice_code(text, correct):
    """The profile's code of an answer: "k" for the keyed answer, else the first eight hex digits of a hash of the normalised text (a wrong answer's text is not stored in the profile)."""
    return "k" if correct else hashlib.sha256(_norm(text).encode("utf-8")).hexdigest()[:8]


def _reveal_hours():
    from backend.review_servings import REVEAL_HOURS

    return REVEAL_HOURS


def answer_shown_recently(session, identifier, moment):
    """True when this session already graded `identifier` less than REVEAL_HOURS before `moment`: every graded verdict shows the right option, so answering the same question again at once
    is practice, not independent evidence (the rule of backend/review_servings.py for spaced reviews, applied to the session diagnostic)."""
    from datetime import timedelta

    from backend.review_servings import REVEAL_HOURS

    for attempt in session.quiz_attempts:
        if attempt.get("question_id") == identifier and attempt.get("format") == "choice" and attempt.get("at"):
            try:
                at = spaced_review.parse_time(attempt["at"])
            except (TypeError, ValueError):
                continue
            if moment - at < timedelta(hours=REVEAL_HOURS):
                return True
    return False


def grade(session, identifier, choice, confidence):
    """Check `choice` (the index into the question's options) against the answer, record the attempt, and return the verdict with the correct answer and the explanation.
    QuizError for an unknown question, a question that was not served, a choice outside the options or an unknown confidence."""
    concept, number, item = quiz_session._lookup(identifier)
    identifier = question_id(concept, number)
    served = (session.quiz_pending.get(identifier) or {}).get("options")
    options = list(served) if served else options_for(identifier)  # the order the learner was shown (a pending question of an older session has none: the fixed order)
    if confidence not in CONFIDENCE:
        raise QuizError("outcome", f"confidence must be one of {', '.join(CONFIDENCE)}, not {confidence!r}.", "Send the learner's confidence: low, medium or high.")
    if isinstance(choice, bool) or not isinstance(choice, int) or not 0 <= choice < len(options):
        raise QuizError("outcome", f"choice must be a number from 0 to {len(options) - 1}, the position of the option picked.", "Send the index of one of the served options.")
    if identifier not in session.quiz_pending:
        raise QuizError("state", f"Question {identifier!r} has not been asked in this session (or its answer is already recorded).", "Request a question with GET /diagnostic/question first.")
    served_at = session.quiz_pending.pop(identifier).get("served_at")
    correct = options[choice] == item["answer"]
    shown = answer_shown_recently(session, identifier, spaced_review.now())
    seconds = round(min(max(time.time() - served_at, 0.0), 3600.0), 1) if isinstance(served_at, (int, float)) else None
    hurried = not shown and mastery_model.rapid_guess(seconds)  # answered too fast to have read the question: not evidence (a provisional threshold, see mastery_model.RAPID_GUESS_SECONDS)
    session.quiz_attempts.append({"question_id": identifier, "concept": concept, "outcome": "knew" if correct else "missed", "revealed": shown, "graded": not shown and not hurried, **({"evidence": "practice"} if shown else {"evidence": "rapid"} if hurried else {}), "correct": correct, "format": "choice", "options": len(options),
                                  "confidence": confidence, "chosen": options[choice], "choice_code": choice_code(options[choice], correct), **({"seconds": seconds} if seconds is not None else {}), "at": spaced_review.stamp(spaced_review.now()),
                                  **({"confused_with": origin} if not correct and (origin := option_origin(options[choice], concept)) else {})})  # the time the answer was given: the spacing rule needs it (an attempt of an older session has none)
    from .quiz_bank import QUIZ_EXPLANATIONS

    record = None if correct else misconceptions.identify(concept, options[choice])
    source = None if correct or record else option_source(options[choice], concept)
    if source and source[1] != "unrelated":
        record = misconceptions.identify(source[0], options[choice])  # a related concept's misconception: the learner may be carrying it over, so its remediation applies
    if record:
        session.quiz_attempts[-1]["misconception"] = record["id"]  # a hypothesis about the learner, from the text they chose: it is not a diagnosis (the record is AI-written and unreviewed)
    verdict = {"question_id": identifier, "correct": correct, "confidence": confidence, "answer": item["answer"], "calibration": calibration_note(correct, confidence), "recorded": not shown,
               **({"evidence": "practice", "note": f"The answer to this question was shown less than {_reveal_hours():.0f} hours ago, so this reply was checked but not counted as assessed."} if shown else {})}
    if (concept, item["question"]) in QUIZ_EXPLANATIONS:
        verdict["explanation"] = QUIZ_EXPLANATIONS[(concept, item["question"])]
    if record:
        verdict["misconception"] = {"id": record["id"], "text": record["text"], "remediation": record["remediation"], "provenance": record["provenance"], "reviewed": record["reviewed"],
                                    **({"about": source[0], "relation": source[1]} if source else {})}
    elif source:  # an unrelated concept's false statement: corrected, but not read as a misconception of this learner about either concept
        foreign = misconceptions.identify(source[0], options[choice])
        verdict["unrelated_option"] = {"about": source[0], "note": f"This option is a false statement about {source[0]}, a different topic; choosing it shows the answer was not known, not a specific misconception.",
                                       **({"correction": foreign["remediation"]} if foreign else {})}
    return verdict


def calibration_note(correct, confidence):
    if confidence == "high" and not correct:
        return "You were sure and it was wrong: this counts against rating the concept mastered until you answer it correctly."
    if confidence == "low" and correct:
        return "Right, though you were unsure: a few more correct answers will make it count."
    return ""


def assessed_summary(session):
    """{concept: {graded, correct, high_confidence_wrong}} from the session's assessed attempts."""
    found: dict[str, Any] = {}
    for attempt in quiz_session._attempts(session):
        if attempt.get("graded"):
            entry = found.setdefault(attempt["concept"], {"graded": 0, "correct": 0, "high_confidence_wrong": 0})
            entry["graded"] += 1
            entry["correct"] += bool(attempt["correct"])
            entry["high_confidence_wrong"] += attempt["confidence"] == "high" and not attempt["correct"]
    return found
