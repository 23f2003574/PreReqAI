"""Structural checks of the question bank (QUIZ_BANK, SUBJECT_QUIZ_BANK and the math subtopics, as quiz_session.ASKABLE): what a machine can verify about a question, not whether it is TRUE or well taught.

Per concept: at least FLOOR questions (TARGET is the depth the mastery rule wants: six correct answers need four questions to avoid repeating one three times); a non-empty stem and answer; a known difficulty; no stem repeated in the bank
and no two stems of one concept nearly the same (token overlap of NEAR_DUPLICATE or more); the answer is not the question; and the multiple-choice view the diagnostic serves (diagnostic.options_for) has exactly OPTIONS distinct options of which exactly
one is the answer. `shortfall()` lists the concepts below TARGET.

PROVENANCE says who wrote what: every question was written by an AI assistant and NO human has reviewed any wording or any fact; a passing validation says only that the structure is sound."""
from typing import Any
import re

FLOOR, TARGET, NEAR_DUPLICATE = 3, 4, 0.8
DIFFICULTIES = ("Easy", "Medium", "Hard")
PROVENANCE = {"bank": "written by an AI assistant, not human-reviewed", "math_quiz_depth": "32 questions written by an AI assistant on 2026-12-02, not human-reviewed; structure validated only"}


def _tokens(text):
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def _same(a, b):
    left, right = _tokens(a), _tokens(b)
    return bool(left and right) and len(left & right) / len(left | right) >= NEAR_DUPLICATE


def shortfall(bank=None):
    """{concept: number of questions} for each concept with fewer than TARGET questions."""
    from backend.tutor.quiz_session import ASKABLE

    return {name: len(items) for name, items in (bank or ASKABLE).items() if len(items) < TARGET}


def validate(bank=None, options=True, floor=FLOOR):
    """[problem] for the whole bank (empty when sound); `options` also checks the multiple-choice view of every question."""
    from backend.tutor import diagnostic
    from backend.tutor.quiz_session import ASKABLE, question_id

    bank = ASKABLE if bank is None else bank
    problems = []
    seen: dict[str, Any] = {}
    for concept, items in bank.items():
        if len(items) < floor:
            problems.append(f"{concept}: only {len(items)} questions (at least {floor})")
        stems: list[Any] = []
        for number, item in enumerate(items, 1):
            where = f"{concept} #{number}"
            question, answer = str(item.get("question", "")).strip(), str(item.get("answer", "")).strip()
            if not question or not answer:
                problems.append(f"{where}: an empty question or answer")
                continue
            if item.get("difficulty") not in DIFFICULTIES:
                problems.append(f"{where}: difficulty {item.get('difficulty')!r} is not one of {DIFFICULTIES}")
            if _tokens(question) == _tokens(answer):
                problems.append(f"{where}: the answer repeats the question")
            key = re.sub(r"\W+", " ", question.lower()).strip()
            if key in seen:
                problems.append(f"{where}: the same question as {seen[key]}")
            seen.setdefault(key, where)
            for earlier_number, earlier in stems:
                if _same(question, earlier):
                    problems.append(f"{where}: nearly the same as #{earlier_number} of this concept")
            stems.append((number, question))
            if options and concept in ASKABLE:
                try:
                    shown = diagnostic.options_for(question_id(concept, number))
                except Exception as error:  # noqa: BLE001 - any failure to build the options is a finding
                    problems.append(f"{where}: its options cannot be built ({type(error).__name__})")
                    continue
                if len(shown) != diagnostic.OPTIONS or len(set(shown)) != len(shown) or sum(1 for option in shown if option == answer) != 1:
                    problems.append(f"{where}: its options are not {diagnostic.OPTIONS} distinct texts with exactly one correct answer")
    return problems
