"""GET /api/review: the learner profile's spaced-review queue (see spaced_review.py)."""
from fastapi import APIRouter, Query
from pydantic import BaseModel

from backend import learner_profile
from backend.api.workflow_result import failure_response, success_body

router = APIRouter(prefix="/api/review", tags=["Spaced review"])


@router.get("")
def review_queue(profile: str | None = None, limit: int = Query(default=10, ge=1, le=100)):
    """Questions due for review now (most overdue first), the next `limit` upcoming ones and each concept's next due time, from the learner profile
    (`profile`, `default` if omitted). Needs PREREQAI_PROFILE_DIR; an unreadable profile answers 409 and is left untouched."""
    directory = learner_profile.configured_directory()
    if not directory:
        return failure_response(404, "review", f"Spaced review needs a learner profile: {learner_profile.PROFILE_DIR_ENV} is not set.",
                                hint=f"Start the server with {learner_profile.PROFILE_DIR_ENV}=/some/private/dir and analyse papers with a `profile`.")
    path = learner_profile.profile_path(directory, profile)
    if path is None:
        return failure_response(422, "review", "Invalid `profile`: a profile name is 1 to 64 letters, digits, hyphens or underscores.",
                                hint="Choose a simple name such as `default`, or omit `profile`.")
    queue, problem = learner_profile.review_queue(path, upcoming_limit=limit)
    if problem:
        return failure_response(409, "review", problem, hint="Repair or delete the file by hand; PreReqAI never overwrites a profile it cannot read.")
    return success_body("Spaced Review", "review", profile=path.stem, **queue)


def _profile_path(profile):
    directory = learner_profile.configured_directory()
    return learner_profile.profile_path(directory, profile) if directory else None


def derive_grade(correct, confidence):
    """The review grade an objectively checked answer earns: a miss is `again`; a right answer is `hard` when the learner was unsure, `good` at medium confidence and `easy` when they were sure (and right)."""
    return "again" if not correct else {"low": "hard", "medium": "good", "high": "easy"}[confidence]


@router.get("/question")
def review_question(question_id: str, profile: str | None = None):
    """A question the profile holds, served for review with its answer options (and without the answer) in an order that changes with each serving, so it cannot be answered by where the right option stood. The answer is checked by
    the server (POST /api/review/answer), never by the learner."""
    from backend.tutor import diagnostic, quiz_session

    path = _profile_path(profile)
    if path is None:
        return failure_response(404, "review", "A review question needs a learner profile: set the profile directory and a valid profile name.", hint=f"Set {learner_profile.PROFILE_DIR_ENV}.")
    full, problem = learner_profile.load_full(path)
    if problem:
        return failure_response(409, "review", problem, hint="Repair or delete the file by hand; PreReqAI never overwrites a profile it cannot read.")
    entry = full["quiz"].get(question_id)
    try:
        concept, number, item = quiz_session._lookup(question_id)
    except quiz_session.QuizError as error:
        return failure_response(404, "review", str(error), hint="Use a question_id from GET /api/review.")
    if entry is None:
        return failure_response(404, "review", f"The profile has no question {question_id!r}.", hint="Review the questions listed by GET /api/review.")
    options = diagnostic.order_for_attempt(quiz_session.question_id(concept, number), entry.get("graded_attempts", 0) + entry.get("attempts", 0))
    return success_body("Spaced Review", "review", profile=path.stem, question_id=question_id, concept=concept, difficulty=item["difficulty"], question=item["question"], options=options,
                        confidence_levels=list(diagnostic.CONFIDENCE), graded=True)


class ReviewAnswer(BaseModel):
    question_id: str
    choice: int
    confidence: str
    profile: str | None = None


@router.post("/answer")
def answer_review(body: ReviewAnswer):
    """Grade a review answer on the server (the option picked against the question's answer) and record it with its confidence as objectively graded evidence: it enters the mastery estimate, restarts the forgetting clock and sets the
    next review time from the grade it earns (again, hard, good or easy; see derive_grade)."""
    from backend.tutor import diagnostic, quiz_session

    path = _profile_path(body.profile)
    if path is None:
        return failure_response(404, "review", "Grading a review needs a learner profile: set the profile directory and a valid profile name.", hint=f"Set {learner_profile.PROFILE_DIR_ENV}.")
    if body.confidence not in diagnostic.CONFIDENCE:
        return failure_response(422, "review", f"confidence must be one of {', '.join(diagnostic.CONFIDENCE)}, not {body.confidence!r}.", hint="Send the learner's confidence: low, medium or high.")
    full, problem = learner_profile.load_full(path)
    if problem:
        return failure_response(409, "review", problem, hint="Repair or delete the file by hand; PreReqAI never overwrites a profile it cannot read.")
    entry = full["quiz"].get(body.question_id)
    try:
        concept, number, item = quiz_session._lookup(body.question_id)
    except quiz_session.QuizError as error:
        return failure_response(404, "review", str(error), hint="Use a question_id from GET /api/review.")
    if entry is None:
        return failure_response(404, "review", f"The profile has no question {body.question_id!r}.", hint="Review the questions listed by GET /api/review.")
    options = diagnostic.order_for_attempt(quiz_session.question_id(concept, number), entry.get("graded_attempts", 0) + entry.get("attempts", 0))
    if isinstance(body.choice, bool) or not 0 <= body.choice < len(options):
        return failure_response(422, "review", f"choice must be a number from 0 to {len(options) - 1}, the position of the option picked.", hint="Send the index of one of the served options.")
    correct = options[body.choice] == item["answer"]
    graded = {"correct": correct, "confidence": body.confidence, "answer_format": "choice"}
    if not correct and (origin := diagnostic.option_origin(options[body.choice], concept)):
        graded["confused_with"] = origin
    grade = derive_grade(correct, body.confidence)
    try:
        updated = learner_profile.record_review(path, body.question_id, concept, grade, difficulty=item["difficulty"], graded=graded)
    except (learner_profile.ProfileError, OSError) as error:
        return failure_response(422, "review", str(error), hint="Review a question the profile knows.")
    from backend.tutor.quiz_bank import QUIZ_EXPLANATIONS

    return success_body("Spaced Review", "review", profile=path.stem, question_id=body.question_id, correct=correct, confidence=body.confidence, answer=item["answer"], grade=grade, evidence="assessed",
                        explanation=QUIZ_EXPLANATIONS.get((concept, item["question"]), ""), calibration=diagnostic.calibration_note(correct, body.confidence), next_review=updated["due"], interval_hours=updated["interval_hours"])


class ReviewGrade(BaseModel):
    question_id: str
    concept: str
    grade: str  # again, hard, good or easy
    profile: str | None = None


@router.post("/grade")
def grade_review(body: ReviewGrade):
    """Record a review the learner graded themselves (again, hard, good or easy): the question's own ease and next review time follow from the grade. This is SELF-REPORTED: it moves the schedule only and never enters the mastery estimate;
    answer the question through POST /api/review/answer for evidence that counts."""
    from backend.tutor.quiz_session import ASKABLE

    directory = learner_profile.configured_directory()
    path = learner_profile.profile_path(directory, body.profile) if directory else None
    if path is None:
        return failure_response(404, "review", "Grading a review needs a learner profile: set the profile directory and a valid profile name.", hint=f"Set {learner_profile.PROFILE_DIR_ENV}.")
    concept, _, number = body.question_id.rpartition(":")
    difficulty = ASKABLE[concept][int(number) - 1]["difficulty"] if concept in ASKABLE and number.isdigit() and 1 <= int(number) <= len(ASKABLE[concept]) else "Medium"
    try:
        entry = learner_profile.record_review(path, body.question_id, body.concept, body.grade, difficulty=difficulty)
    except (learner_profile.ProfileError, OSError) as error:
        return failure_response(422, "review", str(error), hint="Use again, hard, good or easy for a question the profile knows.")
    return success_body("Spaced Review", "review", profile=path.stem, question_id=body.question_id, next_review=entry["due"], interval_hours=entry["interval_hours"], ease=entry["ease"], grade=entry["last_grade"], evidence="self_reported")


@router.get("/schedule")
def review_schedule(profile: str | None = None, cap: int = Query(default=10, ge=1, le=200), days: int = Query(default=30, ge=1, le=365)):
    """The profile's reviews laid out over days, never more than `cap` on a day; overdue work spreads over the first days and what falls beyond `days` is listed as deferred."""
    directory = learner_profile.configured_directory()
    path = learner_profile.profile_path(directory, profile) if directory else None
    if path is None:
        return failure_response(404, "review", "The review schedule needs a learner profile: set the profile directory and a valid profile name.", hint=f"Set {learner_profile.PROFILE_DIR_ENV}.")
    schedule, problem = learner_profile.review_schedule(path, None, cap, days)
    if problem:
        return failure_response(409, "review", problem, hint="Repair or delete the file by hand; PreReqAI never overwrites a profile it cannot read.")
    return success_body("Spaced Review", "review", profile=path.stem, **schedule)
