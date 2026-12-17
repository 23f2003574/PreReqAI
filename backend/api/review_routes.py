"""GET /api/review: the learner profile's spaced-review queue (see spaced_review.py)."""
from fastapi import APIRouter, Query

from backend import learner_profile
from backend.api.workflow_result import StrictRequest, failure_response, success_body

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
    the server (POST /api/review/answer), never by the learner. Each call opens a serving (`serving`, see backend/review_servings.py) that takes exactly one answer; `graded` is False when the question's
    answer was shown less than REVEAL_HOURS ago, so a reply now would be checked but not recorded."""
    from backend.tutor import diagnostic, quiz_session

    path = _profile_path(profile)
    if path is None:
        return failure_response(404, "review", "A review question needs a learner profile: set the profile directory and a valid profile name.", hint=f"Set {learner_profile.PROFILE_DIR_ENV}.")
    full, problem = learner_profile.load_full(path)
    if problem:
        return failure_response(409, "review", problem, hint="Repair or delete the file by hand; PreReqAI never overwrites a profile it cannot read.")
    entry = full["quiz"].get(question_id)
    if entry is not None and entry.get("paper_item"):
        return _serve_paper(path, question_id, entry)
    try:
        concept, number, item = quiz_session._lookup(question_id)
    except quiz_session.QuizError as error:
        return failure_response(404, "review", str(error), hint="Use a question_id from GET /api/review.")
    if entry is None:
        return failure_response(404, "review", f"The profile has no question {question_id!r}.", hint="Review the questions listed by GET /api/review.")
    from backend import review_servings, spaced_review

    options = diagnostic.order_for_attempt(quiz_session.question_id(concept, number), entry.get("graded_attempts", 0) + entry.get("attempts", 0))
    moment = spaced_review.now()
    try:
        serving = review_servings.open_serving(path.parent, path.stem, question_id, options, moment)
    except OSError as error:
        return failure_response(500, "review", f"The review could not be opened ({getattr(error, 'strerror', None) or error}).")
    return success_body("Spaced Review", "review", profile=path.stem, question_id=question_id, concept=concept, difficulty=item["difficulty"], question=item["question"], options=options,
                        confidence_levels=list(diagnostic.CONFIDENCE), graded=not review_servings.revealed_recently(entry, moment, learner_profile.load_reveals(path).get(question_id)), serving=serving)


class ReviewAnswer(StrictRequest):
    question_id: str
    choice: int | None = None  # the position of the option picked (bank questions and true/false paper claims)
    attempt: str | None = None  # the typed answer of a fill-in-the-blank paper question
    confidence: str
    profile: str | None = None
    serving: str | None = None  # the `serving` of GET /api/review/question; optional, but when sent it must name the open serving


@router.post("/answer")
def answer_review(body: ReviewAnswer):
    """Grade a review answer on the server (the option picked against the question's answer) and record it with its confidence as objectively graded evidence: it enters the mastery estimate, restarts the forgetting clock and sets the
    next review time from the grade it earns (again, hard, good or easy; see derive_grade). One answer per serving: the question must have been fetched (GET /api/review/question) and not yet answered since,
    else 409 and nothing changes. A question whose answer was shown less than review_servings.REVEAL_HOURS (12) ago is checked and explained (`evidence` "practice", `recorded` False) but not recorded: neither
    the mastery estimate nor the schedule moves, so re-answering right after seeing the answer can neither raise mastery nor push the next review away."""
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
    if entry is not None and entry.get("paper_item"):
        return _answer_paper(path, body, entry)
    if body.choice is None:
        return failure_response(422, "review", "choice is required: the position of the option picked.", hint="Send the index of one of the served options.")
    try:
        concept, number, item = quiz_session._lookup(body.question_id)
    except quiz_session.QuizError as error:
        return failure_response(404, "review", str(error), hint="Use a question_id from GET /api/review.")
    if entry is None:
        return failure_response(404, "review", f"The profile has no question {body.question_id!r}.", hint="Review the questions listed by GET /api/review.")
    from backend import review_servings, spaced_review

    shown = len(diagnostic.order_for_attempt(quiz_session.question_id(concept, number), entry.get("graded_attempts", 0) + entry.get("attempts", 0)))
    if isinstance(body.choice, bool) or not 0 <= body.choice < shown:
        return failure_response(422, "review", f"choice must be a number from 0 to {shown - 1}, the position of the option picked.", hint="Send the index of one of the served options.")
    moment = spaced_review.now()
    serving = review_servings.take(path.parent, path.stem, body.question_id, body.serving, moment)
    if serving is None:
        return failure_response(409, "review", "This question has no open serving: it was already answered, never fetched, or fetched too long ago.",
                                hint="Fetch it again with GET /api/review/question; each serving takes one answer.")
    options = serving["options"]
    if not 0 <= body.choice < len(options):
        return failure_response(422, "review", f"choice must be a number from 0 to {len(options) - 1}, the position of the option picked.", hint="Send the index of one of the served options.")
    correct = options[body.choice] == item["answer"]
    graded = {"correct": correct, "confidence": body.confidence, "answer_format": "choice"}
    if not correct and (origin := diagnostic.option_origin(options[body.choice], concept)):
        graded["confused_with"] = origin
    grade = derive_grade(correct, body.confidence)
    from backend.tutor.quiz_bank import QUIZ_EXPLANATIONS

    if review_servings.revealed_recently(entry, moment, learner_profile.load_reveals(path).get(body.question_id)):
        return success_body("Spaced Review", "review", profile=path.stem, question_id=body.question_id, correct=correct, confidence=body.confidence, answer=item["answer"], grade=grade, evidence="practice", recorded=False,
                            explanation=QUIZ_EXPLANATIONS.get((concept, item["question"]), ""), calibration=diagnostic.calibration_note(correct, body.confidence), next_review=entry["due"], interval_hours=entry["interval_hours"],
                            note=f"The answer to this question was shown less than {review_servings.REVEAL_HOURS:.0f} hours ago, so this reply was checked but not recorded.")
    if hurried := _rapid(serving, moment):
        return success_body("Spaced Review", "review", profile=path.stem, question_id=body.question_id, correct=correct, confidence=body.confidence, answer=item["answer"], grade=grade, evidence="rapid", recorded=False,
                            explanation=QUIZ_EXPLANATIONS.get((concept, item["question"]), ""), calibration=diagnostic.calibration_note(correct, body.confidence), next_review=entry["due"], interval_hours=entry["interval_hours"], note=hurried)
    try:
        updated = learner_profile.record_review(path, body.question_id, concept, grade, moment=moment, difficulty=item["difficulty"], graded=graded)
    except (learner_profile.ProfileError, OSError) as error:
        return failure_response(422, "review", str(error), hint="Review a question the profile knows.")
    return success_body("Spaced Review", "review", profile=path.stem, question_id=body.question_id, correct=correct, confidence=body.confidence, answer=item["answer"], grade=grade, evidence="assessed", recorded=True,
                        explanation=QUIZ_EXPLANATIONS.get((concept, item["question"]), ""), calibration=diagnostic.calibration_note(correct, body.confidence), next_review=updated["due"], interval_hours=updated["interval_hours"])


def _rapid(serving, moment):
    """The note for a review answer given faster than the provisional rapid-guess threshold (mastery_model.RAPID_GUESS_SECONDS, the one the diagnostic uses), or None for an ordinary answer."""
    from backend import mastery_model, review_servings

    seconds = review_servings.response_seconds(serving, moment)
    if not mastery_model.rapid_guess(seconds):
        return None
    return (f"Answered {seconds:.1f} seconds after the question was served, under the {mastery_model.RAPID_GUESS_SECONDS:g}-second rapid-guess threshold (provisional, not fitted to learners): "
            "it was checked but not recorded, and the review schedule is unchanged.")


class ReviewGrade(StrictRequest):
    question_id: str
    concept: str | None = None  # optional, for older clients: the stored entry names the concept; a different one is refused (422)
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
    try:  # the stored entry is the authority on the concept: a grade moves the schedule of a question the learner answered, never its concept, and never creates one
        entry = learner_profile.record_review(path, body.question_id, body.concept, body.grade, difficulty=difficulty, existing_only=True)
    except learner_profile.UnknownQuestion as error:
        return failure_response(404, "review", str(error), hint="Grade a question listed by GET /api/review.")
    except (learner_profile.ProfileError, OSError) as error:
        return failure_response(422, "review", str(error), hint="Use again, hard, good or easy for a question the profile knows.")
    return success_body("Spaced Review", "review", profile=path.stem, question_id=body.question_id, next_review=entry["due"], interval_hours=entry["interval_hours"], ease=entry["ease"], grade=entry["last_grade"], concept=entry["concept"], evidence="self_reported")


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


PAPER_OPTIONS = {"claim": ["true", "false"], "cloze": []}  # a true/false claim is answered by picking; a fill-in-the-blank by typing the term


def _serve_paper(path, question_id, entry):
    """A recorded paper question (learner_profile.paper_item) served for review: its prompt, its options (none for a typed answer) and where it comes from, never its answer or quotation."""
    from backend import review_servings, spaced_review
    from backend.tutor import diagnostic

    from backend.tutor import paper_quiz

    item = entry["paper_item"]
    options, moment = PAPER_OPTIONS[item["kind"]], spaced_review.now()
    prompt, concept = item["prompt"], entry["concept"]
    if item["kind"] == "cloze":  # the concept is the answer: never shown before it; a prompt stored before the leak checks has every visible form of the answer blanked
        forms = paper_quiz.answer_forms(item["answer"], entry["concept"], item.get("aliases") or ())
        prompt, concept = paper_quiz.conceal(prompt, forms), None
        if item.get("section") and paper_quiz.shows_answer(item["section"], forms):
            item = {**item, "section": None}
    try:
        serving = review_servings.open_serving(path.parent, path.stem, question_id, options, moment)
    except OSError as error:
        return failure_response(500, "review", f"The review could not be opened ({getattr(error, 'strerror', None) or error}).")
    return success_body("Spaced Review", "review", profile=path.stem, question_id=question_id, **({"concept": concept} if concept else {}), difficulty="Medium", question=prompt, options=options,
                        answer_format="choice" if options else "text", kind=item["kind"], paper=item.get("paper"), page_number=item.get("page_number"), section=item.get("section"),
                        confidence_levels=list(diagnostic.CONFIDENCE), graded=not review_servings.revealed_recently(entry, moment, learner_profile.load_reveals(path).get(question_id)), serving=serving)


def _answer_paper(path, body, entry):
    """Grade a review answer to a recorded paper question with the paper quiz's own check (true/false, or the term and its aliases) and record it as assessed evidence like a bank review; the reply carries the
    quotation, page and section it was made from. The same serving and reveal-window rules apply."""
    from backend import review_servings, spaced_review
    from backend.tutor import diagnostic, paper_quiz

    item = entry["paper_item"]
    options = PAPER_OPTIONS[item["kind"]]
    if options and body.choice is not None and (isinstance(body.choice, bool) or not 0 <= body.choice < len(options)):
        return failure_response(422, "review", f"choice must be a number from 0 to {len(options) - 1}, the position of the option picked.", hint="Send the index of one of the served options.")
    attempt = options[body.choice] if options and body.choice is not None else (body.attempt or "").strip()
    if not attempt:
        return failure_response(422, "review", "An answer is required: `choice` for a true/false question, `attempt` (the typed term) for a fill-in-the-blank.", hint="Send what the learner answered.")
    moment = spaced_review.now()
    serving = review_servings.take(path.parent, path.stem, body.question_id, body.serving, moment)
    if serving is None:
        return failure_response(409, "review", "This question has no open serving: it was already answered, never fetched, or fetched too long ago.",
                                hint="Fetch it again with GET /api/review/question; each serving takes one answer.")
    correct = paper_quiz.check(item, attempt)
    grade = derive_grade(correct, body.confidence)
    source = {"quotation": item["quotation"], "page_number": item.get("page_number"), "section": item.get("section"), "paper": item.get("paper")}
    common = {"profile": path.stem, "question_id": body.question_id, "concept": entry["concept"], "correct": correct, "confidence": body.confidence, "answer": item["answer"], "grade": grade, "explanation": "",
              "calibration": diagnostic.calibration_note(correct, body.confidence), **source}
    if review_servings.revealed_recently(entry, moment, learner_profile.load_reveals(path).get(body.question_id)):
        return success_body("Spaced Review", "review", **common, evidence="practice", recorded=False, next_review=entry["due"], interval_hours=entry["interval_hours"],
                            note=f"The answer to this question was shown less than {review_servings.REVEAL_HOURS:.0f} hours ago, so this reply was checked but not recorded.")
    if options and (hurried := _rapid(serving, moment)):  # a typed (cloze) answer is never a rapid guess: typing the term takes as long as it takes
        return success_body("Spaced Review", "review", **common, evidence="rapid", recorded=False, next_review=entry["due"], interval_hours=entry["interval_hours"], note=hurried)
    graded = {"correct": correct, "confidence": body.confidence, "answer_format": "choice" if options else "text"}
    try:
        updated = learner_profile.record_review(path, body.question_id, entry["concept"], grade, moment=moment, graded=graded)
    except (learner_profile.ProfileError, OSError) as error:
        return failure_response(422, "review", str(error), hint="Review a question the profile knows.")
    return success_body("Spaced Review", "review", **common, evidence="assessed", recorded=True, next_review=updated["due"], interval_hours=updated["interval_hours"])
