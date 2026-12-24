"""A study plan that adapts to what the learner has shown (assessed answers), with every change explained and reversible.

Input: the analysis report's plan (study_calendar.plan_inputs), the session's assessed attempts (graded diagnostic answers, see tutor/diagnostic.py) and the learner's overrides. Rules:
* compress: at least MIN_GRADED assessed answers on at least MIN_DISTINCT different questions of the step's subject, accuracy at least COMPRESS_ACCURACY, no confidently wrong answer:
  the step's hours become COMPRESS_FACTOR of the original (never below MIN_HOURS or above the original); it stays in the plan;
* remediate: at least 2 assessed answers with accuracy at most REMEDIATE_ACCURACY, or two confidently wrong answers: hours grow by REMEDIATE_FACTOR (at most +50 percent) and the
  questions missed come back as a remediation list (question, correct answer, explanation);
* otherwise the step is kept as planned (too little evidence is never a reason to change a plan).
Evidence also comes from the learner's persistent profile (earlier sessions and papers): a concept the profile rates "mastered" by the assessed-answer estimate (backend/learner_profile.mastery) counts as evidence for a step on that concept when this session has none of its own, so a prerequisite already demonstrated is shortened (or, for a mathematical skill, skipped) in a new paper's plan, with the reason saying the evidence is from the profile. A profile concept that is "needs_refresh" (its reviews are long overdue), "progressing", "needs_practice" or self-reported never changes a plan, and this session's own assessed answers always win over the profile's. Self-reported answers are not evidence here. A concept the profile rates "needs_refresh" (mastered once, then lapsed under the forgetting model of backend/mastery_model.py) gets a "refresh" step: REFRESH_FACTOR of the original hours (never below MIN_HOURS or above the original), with the reason naming the probability at the last answer, the days since and the decayed probability, so lapsed knowledge is revisited briefly instead of studied from scratch or ignored; this session's own assessed answers win over it, and a "reject" override restores the full hours. A learner's override ("reject") restores a step to its original hours; "restore" brings the adaptation back. Nothing is saved by this module."""
from typing import Any
from math import isfinite

MIN_GRADED, MIN_DISTINCT = 3, 2
COMPRESS_ABILITY = 0.45  # P(ability >= 0.8) under the mastery posterior (backend/mastery_model.py, ability_posterior) must reach this before a step is compressed (it equals the mastery rule's MASTERED_ABILITY_P)
COMPRESS_ACCURACY, COMPRESS_FACTOR, MIN_HOURS = 0.85, 0.3, 0.5
REMEDIATE_ACCURACY, REMEDIATE_FACTOR = 0.5, 1.5
REMEDIATE_P = 0.5  # low lifetime accuracy asks for more time only while the mastery estimate (which weighs the order of the answers) is also below this: a learner who has since recovered is not given the extra hours
REFRESH_FACTOR = 0.5  # a lapsed concept was once demonstrated, so a refresh takes half the original study time (a stated heuristic)


REPEATED_MISCONCEPTION = 2  # the same misconception chosen this many times changes the plan


def evidence_from_attempts(attempts):
    """{concept: {graded, correct, distinct_correct, high_confidence_wrong, missed: [question ids]}} from the assessed attempts only."""
    found: dict[str, Any] = {}
    per_concept: dict[str, Any] = {}
    for attempt in attempts:
        if not attempt.get("graded"):
            continue
        per_concept.setdefault(attempt["concept"], []).append(attempt)
        entry = found.setdefault(attempt["concept"], {"graded": 0, "correct": 0, "correct_questions": set(), "high_confidence_wrong": 0, "missed": [], "misconceptions": {}})
        entry["graded"] += 1
        if attempt["correct"]:
            entry["correct"] += 1
            entry["correct_questions"].add(attempt["question_id"])
        else:
            entry["missed"].append(attempt["question_id"])
            entry["high_confidence_wrong"] += attempt.get("confidence") == "high"
            if attempt.get("misconception"):
                entry["misconceptions"][attempt["misconception"]] = entry["misconceptions"].get(attempt["misconception"], 0) + 1
    for entry in found.values():
        entry["distinct_correct"] = len(entry.pop("correct_questions"))
        entry["missed"] = list(dict.fromkeys(entry["missed"]))
    from backend import mastery_model

    for concept, entry in found.items():  # the same estimate the profile uses, over this session's answers in the order they were given
        estimate = mastery_model.estimate_attempts(per_concept[concept])
        entry.update({"p_mastery": estimate["p"], "p_knows": estimate["p_knows"], "mastery_low": estimate["low"], "mastery_high": estimate["high"], "p_mastered_ability": estimate.get("p_mastered_ability", 1.0), "mastered": estimate["mastered"], "spaced": estimate["timed"] and estimate["spaced_blocks"] >= mastery_model.MIN_BLOCKS})
    return found


def profile_evidence(quiz, now=None):
    """{concept: evidence} in the shape of evidence_from_attempts for the concepts a learner profile's quiz history rates "mastered" (assessed answers only, still fresh: see learner_profile.mastery), each marked
    "source": "profile". Concepts in any other state, and a profile that cannot be used, give nothing."""
    from backend import learner_profile, mastery_model

    found = {}
    for item in learner_profile.mastery(quiz or {}, now):
        if item["status"] != "mastered" or item.get("evidence") != "assessed":
            continue
        found[item["concept"]] = {"graded": item["graded_attempts"], "correct": item["graded_correct"], "distinct_correct": min(item["questions"], item["graded_correct"]), "high_confidence_wrong": item["high_confidence_wrong"],
                                  "missed": [], "p_mastery": item["p_mastery"], "p_knows": item.get("p_knows", item["p_mastery"]), "mastery_low": item["mastery_low"], "mastery_high": item["mastery_high"], "p_mastered_ability": item.get("p_mastered_ability", 1.0), "mastered": True, "spaced": item.get("spaced_blocks", 0) >= mastery_model.MIN_BLOCKS, "source": "profile"}
    return found


def failed_evidence(quiz, now=None):
    """{concept: evidence} for the concepts whose assessed answers in a learner profile call for more time by the same thresholds as a session's own answers (see decide), and that the learner has not recovered
    from since (the knowledge probability is still below REMEDIATE_P). Self-reported answers, too few answers and mixed results change nothing. Marked "source": "profile"."""
    from backend import learner_profile

    found = {}
    for item in learner_profile.mastery(quiz or {}, now):
        if item.get("evidence") != "assessed" or item["status"] in ("mastered", "needs_refresh") or item["p_knows"] >= REMEDIATE_P:
            continue
        missed = [question for question, entry in (quiz or {}).items() if entry["concept"] == item["concept"] and entry.get("graded_correct", 0) < entry.get("graded_attempts", 0)]
        evidence = {"graded": item["graded_attempts"], "correct": item["graded_correct"], "distinct_correct": min(item["questions"], item["graded_correct"]), "high_confidence_wrong": item["high_confidence_wrong"], "missed": missed,
                    "p_mastery": item["p_mastery"], "p_knows": item["p_knows"], "mastery_low": item["mastery_low"], "mastery_high": item["mastery_high"], "p_mastered_ability": item["p_mastered_ability"], "mastered": False, "source": "profile"}
        if decide(item["concept"], 0.0, evidence)[0] == "remediate":
            found[item["concept"]] = evidence
    return found


def lapsed_evidence(quiz, now=None):
    """{concept: {"lapsed": True, ...}} for the concepts a learner profile's quiz history rates "needs_refresh": assessed mastery that the forgetting model has let lapse (see learner_profile.mastery). Marked "source": "profile"."""
    from backend import learner_profile

    return {item["concept"]: {"lapsed": True, "source": "profile", "p_mastery": item["p_mastery"], "p_at_last_answer": item.get("p_at_last_answer"), "days_since_evidence": item.get("days_since_evidence"),
                              "graded": item["graded_attempts"], "correct": item["graded_correct"], "high_confidence_wrong": item["high_confidence_wrong"], "missed": []}
            for item in learner_profile.mastery(quiz or {}, now) if item["status"] == "needs_refresh" and item.get("evidence") == "assessed"}


def profile_quiz(session):
    """The quiz history of the session's learner profile, or None when the session has no profile, the profiles directory is not configured or the file cannot be read."""
    from backend import learner_profile

    directory = learner_profile.configured_directory()
    name = getattr(session, "profile", None)
    if not directory or not name:
        return None
    try:
        profile, problem = learner_profile.load_cached(learner_profile.profile_path(directory, name))
    except (learner_profile.ProfileError, OSError):
        return None
    return None if problem else profile["quiz"]


def repeated_misconceptions(evidence):
    """[(record, times)] for the misconceptions the learner chose at least REPEATED_MISCONCEPTION times (most often first): the same wrong belief, not scattered slips."""
    from backend.tutor import misconceptions

    found = [(misconceptions.BY_ID[i], n) for i, n in ((evidence or {}).get("misconceptions") or {}).items() if n >= REPEATED_MISCONCEPTION and i in misconceptions.BY_ID]
    return sorted(found, key=lambda pair: (-pair[1], pair[0]["id"]))


def _remediation(question_ids, evidence=None):
    from backend.tutor.quiz_bank import QUIZ_EXPLANATIONS
    from backend.tutor.quiz_session import QuizError, _lookup

    items = []
    for identifier in question_ids:
        try:
            concept, _, item = _lookup(identifier)
        except QuizError:
            continue
        items.append({"kind": "question", "question_id": identifier, "question": item["question"], "answer": item["answer"], "explanation": QUIZ_EXPLANATIONS.get((concept, item["question"]), "")})
    for record, times in repeated_misconceptions(evidence):  # the correction of a belief chosen again and again comes first
        items.insert(0, {"kind": "correction", "misconception_id": record["id"], "misconception": record["text"], "times_chosen": times, "correction": record["remediation"], "provenance": record["provenance"], "reviewed": record["reviewed"]})
    return items


def decide(concept, hours, evidence):
    """(action, factor, reason) for one step from its assessed evidence."""
    if evidence and evidence.get("lapsed"):
        days, earlier = evidence.get("days_since_evidence"), evidence.get("p_at_last_answer")
        was = (f"estimated {earlier:.2f} at the last graded answer" if earlier is not None else "mastery shown") + (f", {days:.0f} days ago" if isinstance(days, (int, float)) else "")
        return "refresh", REFRESH_FACTOR, (f"you showed mastery in your learner profile ({was}), and the forgetting model now puts it at {evidence['p_mastery']:.2f}: "
                                           "a short refresh is planned instead of the full study time; answering a few questions again will confirm it.")
    if not evidence:
        return "keep", 1.0, "No assessed answers yet: the plan is unchanged. Answer a few diagnostic questions to adapt it."
    graded, correct, accuracy = evidence["graded"], evidence["correct"], evidence["correct"] / evidence["graded"]
    summary = f"{correct} of {graded} assessed answers correct" + (" in your learner profile (earlier sessions)" if evidence.get("source") == "profile" else "")
    repeated = repeated_misconceptions(evidence)
    if repeated:
        record, times = repeated[0]
        return "remediate", REMEDIATE_FACTOR, f"{summary}; you chose the same wrong idea {times} times (\"{record['text']}\"; {record['remediation']}): more time is planned and its correction is listed first (a hypothesis from your choices, written by an AI and not human-reviewed)."
    if evidence["high_confidence_wrong"] >= 2 or (graded >= 2 and accuracy <= REMEDIATE_ACCURACY and evidence.get("p_knows", evidence.get("p_mastery", 0.0)) < REMEDIATE_P):
        why = f"{summary}" + (f", {evidence['high_confidence_wrong']} of the misses with high confidence" if evidence["high_confidence_wrong"] else "")
        return "remediate", REMEDIATE_FACTOR, f"{why}: more time is planned and the questions you missed are listed to review."
    if str(concept).startswith("Math: ") and evidence.get("mastered") and evidence.get("spaced"):  # a mathematical skill the learner has demonstrated (see math_plan.py): the step can be skipped
        return "skip", 0.0, f"{summary}, estimated ability {evidence['p_mastery']:.2f}: mastery is demonstrated, so this step can be skipped (reject to study it anyway)."
    if graded >= MIN_GRADED and evidence["distinct_correct"] >= MIN_DISTINCT and accuracy >= COMPRESS_ACCURACY and not evidence["high_confidence_wrong"] \
            and evidence.get("p_mastered_ability", 1.0) >= COMPRESS_ABILITY:
        return "compress", COMPRESS_FACTOR, f"{summary} across {evidence['distinct_correct']} different questions: a short refresher is planned instead of the full study time."
    return "keep", 1.0, f"{summary}{' (estimated ability ' + format(evidence['p_mastery'], '.2f') + ', 90% interval ' + format(evidence['mastery_low'], '.2f') + '-' + format(evidence['mastery_high'], '.2f') + ')' if 'p_mastery' in evidence else ''}: not yet enough to change the plan (compressing needs {MIN_GRADED} answers on {MIN_DISTINCT} questions at {int(COMPRESS_ACCURACY * 100)}%)."


def _keeps_profile_mastery(own):
    """Whether mastery the learner profile shows should stand against this session's own assessed answers `own`: when there are none, or too few to decide alone (under MIN_GRADED)
    and all of them correct. Any miss in this session, or enough answers to judge alone, lets the session decide."""
    return own is None or (own["graded"] < MIN_GRADED and own["correct"] == own["graded"] and not own.get("high_confidence_wrong"))


def propose(report, attempts, overrides=None, calendar=None, profile=None, now=None):
    """{"adjustments": [...], "plan": [...], "remediation": {concept: [...]}, "hours_before", "hours_after", "feasibility"} for the report's unstudied steps. `profile` is None or the quiz history of the learner's profile (see profile_evidence); `calendar` is None or a dict
    {today: date, deadline, daily_hours, weekdays, reserved (hours that spaced reviews take each day)}; with it the schedule before and after is checked against the deadline."""
    from backend import study_calendar

    steps, importance, studied = study_calendar.plan_inputs(report)
    evidence, overrides = evidence_from_attempts(attempts), overrides or {}
    for concept, found in profile_evidence(profile, now).items():  # this session's own assessed answers win when they show a problem or are enough to judge alone; the profile fills the rest
        if _keeps_profile_mastery(evidence.get(concept)):
            evidence[concept] = found  # (the profile already holds this session's answers too, so nothing is counted twice)
    for concept, found in lapsed_evidence(profile, now).items():  # lapsed mastery: a short refresh, unless this session has assessed answers of its own
        evidence.setdefault(concept, found)
    for concept, found in failed_evidence(profile, now).items():  # what earlier sessions' assessed answers show is still missing, for a new paper too
        own = evidence.get(concept)  # (the profile already holds this session's answers too, so one or two of them do not hide the earlier failures)
        if own is None or (own["graded"] < MIN_GRADED and decide(concept, 0.0, own)[0] == "keep"):
            evidence[concept] = found
    adjustments, plan, remediation = [], [], {}
    for step in steps:
        action, factor, reason = decide(step.concept, step.estimated_hours, evidence.get(step.concept))
        original = step.estimated_hours
        adjusted = original
        if action == "compress":
            adjusted = round(min(original, max(MIN_HOURS, original * factor)), 2)
        elif action == "refresh":
            adjusted = round(min(original, max(MIN_HOURS, original * factor)), 2)
        elif action == "remediate":
            adjusted = round(original * factor, 2)
        elif action == "skip":
            adjusted = 0.0
        overridden = overrides.get(step.concept) == "reject" and action != "keep"
        if overridden:
            adjusted = original
        if action == "remediate" and not overridden:
            remediation[step.concept] = _remediation(evidence[step.concept]["missed"], evidence[step.concept])
        if action != "keep" or step.concept in evidence:
            adjustments.append({"concept": step.concept, "action": action, "original_hours": original, "adjusted_hours": adjusted, "reason": reason, "overridden": overridden,
                                "evidence": {k: v for k, v in evidence.get(step.concept, {}).items()}, "can_override": action != "keep"})
        plan.append({"concept": step.concept, "hours": adjusted, "original_hours": original, "adapted": adjusted != original, "importance": importance.get(step.concept)})
    for concept in claimed_known(report):  # a subject the learner called known, whose assessed answers (here or in the learner profile) say otherwise, comes back as a step (the stored known list is left alone)
        if concept in {s.concept for s in steps} or concept not in evidence or concept in studied:  # studied since it was planned again: the learner's mark completes the step
            continue
        action, _, reason = decide(concept, 0.0, evidence[concept])
        if action != "remediate":
            continue
        hours = _known_hours(concept)
        overridden = overrides.get(concept) == "reject"
        adjusted = 0.0 if overridden else hours
        remediation[concept] = [] if overridden else _remediation(evidence[concept]["missed"], evidence[concept])
        adjustments.append({"concept": concept, "action": "reinstate", "original_hours": 0.0, "adjusted_hours": adjusted, "reason": f"you said you know this, but {reason}".replace("more time is planned", "it is planned again"),
                            "overridden": overridden, "evidence": dict(evidence[concept]), "can_override": True})
        plan.append({"concept": concept, "hours": adjusted, "original_hours": 0.0, "adapted": adjusted != 0.0, "importance": None, "reinstated": True})
    planned_hours = {step["concept"]: step["estimated_hours"] for step in [*report.get("learning_plan", []), *report.get("math_plan", [])]}
    for concept in studied:  # a subject the learner marked studied, whose assessed answers say it is not learnt, comes back as a step too (the studied mark itself is left alone)
        if concept not in evidence or concept in {item["concept"] for item in plan} or concept in claimed_known(report):  # a known subject planned again and then studied is done
            continue
        action, _, reason = decide(concept, 0.0, evidence[concept])
        if action != "remediate":
            continue
        hours = float(planned_hours.get(concept) or _known_hours(concept))
        overridden = overrides.get(concept) == "reject"
        adjusted = 0.0 if overridden else hours
        remediation[concept] = [] if overridden else _remediation(evidence[concept]["missed"], evidence[concept])
        adjustments.append({"concept": concept, "action": "reinstate", "original_hours": 0.0, "adjusted_hours": adjusted, "reason": f"you marked this studied, but {reason}".replace("more time is planned", "it is planned again"),
                            "overridden": overridden, "evidence": dict(evidence[concept]), "can_override": True, "studied": True})
        plan.append({"concept": concept, "hours": adjusted, "original_hours": 0.0, "adapted": adjusted != 0.0, "importance": importance.get(concept), "reinstated": True, "studied": True})
    reinstated = {item["concept"] for item in plan if item.get("reinstated")}
    failing = [a["concept"] for a in adjustments if a["action"] == "remediate" and not a["overridden"]] + [a["concept"] for a in adjustments if a["action"] == "reinstate" and not a["overridden"]]
    for dependent in failing:  # root cause: a subject the learner called known (so it was skipped), that the failing concept needs and that no assessed answers back up
        for subject in _upstream(dependent):
            was_studied = subject in studied and subject not in claimed_known(report)  # a subject marked studied was skipped just like one called known
            if subject in reinstated or (subject not in claimed_known(report) and not was_studied) or subject in {s.concept for s in steps}:
                continue
            found = evidence.get(subject)
            if found and (found.get("mastered") or (found["graded"] >= MIN_GRADED and found["correct"] / found["graded"] >= COMPRESS_ACCURACY)):
                continue  # sufficiently demonstrated: not the cause
            overridden = overrides.get(subject) == "reject"
            hours = 0.0 if overridden else (float(planned_hours.get(subject) or _known_hours(subject)) if was_studied else _known_hours(subject))
            reinstated.add(subject)
            entry = {"concept": subject, "hours": hours, "original_hours": 0.0, "adapted": hours != 0.0, "importance": importance.get(subject) if was_studied else None, "reinstated": True, "before": dependent, **({"studied": True} if was_studied else {})}
            plan.append(entry)
            claim = f"you marked {subject} studied" if was_studied else f"you said you know {subject}"
            adjustments.append({"concept": subject, "action": "reinstate", "original_hours": 0.0, "adjusted_hours": hours, "overridden": overridden, "can_override": True, "evidence": dict(found or {}), "before": dependent,
                                **({"studied": True} if was_studied else {}),
                                "reason": f"{claim}, but you are struggling with {dependent}, which needs it, and no assessed answers show {subject}: it is planned again before {dependent} (a quick check will confirm it)."})
    plan = _in_dependency_order(plan)  # every subject planned again goes before the first step that builds on it, and after what it builds on itself
    position = {item["concept"]: i for i, item in enumerate(plan)}
    adjustments.sort(key=lambda a: (1, position[a["concept"]]) if a["action"] == "reinstate" else (0, 0))  # the changes to the plan's own steps, then the reinstated ones in study order
    from backend import learner_profile

    wrong: dict[Any, Any] = {}
    picks: dict[Any, Any] = {}
    for attempt in attempts:  # this session's wrong graded answers, and those that picked another concept's answer
        if attempt.get("graded") and not attempt.get("correct"):
            question = attempt.get("question_id") or f"{attempt.get('concept')}:?"
            mine = wrong.setdefault(attempt.get("concept"), {})
            mine[question] = mine.get(question, 0) + 1
            if attempt.get("confused_with"):
                pair = picks.setdefault((attempt["concept"], attempt["confused_with"]), {})
                pair[question] = pair.get(question, 0) + 1
    confusions = [{**row, "advice": f"You keep taking {row['concept']} for {row['confused_with']}, more often than guessing would: study how they differ before the next quiz." if row["status"] == "recurring"
                   else f"You picked {row['confused_with']}'s answer for {row['concept']} {row['count']} times, which guessing could also explain: worth a look at how they differ."}
                  for row in learner_profile.confusion_rows(wrong, picks)]
    result = {"guarded": guarded(report), "confusions": confusions, "adjustments": adjustments, "plan": plan, "remediation": remediation, "hours_before": round(sum(s.estimated_hours for s in steps), 2), "hours_after": round(sum(p["hours"] for p in plan), 2)}
    if calendar:
        from types import SimpleNamespace

        def schedule(work):
            built = study_calendar.build_calendar([SimpleNamespace(concept=concept, estimated_hours=hours) for concept, hours in work], importance, calendar["daily_hours"], calendar["today"],
                                                  calendar.get("weekdays"), calendar.get("deadline"), reserved=calendar.get("reserved"))
            return {"finish_date": built["finish_date"], **built["feasibility"]}

        # "after" is the whole adapted plan, the reinstated steps included, as the calendar lays it out (a step with no hours left takes no day)
        result["feasibility"] = {"before": schedule([(s.concept, s.estimated_hours) for s in steps]), "after": schedule([(p["concept"], p["hours"]) for p in plan if p["hours"] > 0])}
    return result


SUBJECT_NEEDS = {  # what the prerequisite subjects themselves build on (they have no rule of their own): curated, matching the planner's study order
    "Neural Networks": ("Linear Algebra", "Calculus", "Optimization"), "Attention": ("Linear Algebra", "Probability"), "Statistics": ("Probability",), "Information Theory": ("Probability",),
    "Stochastic Processes": ("Probability",), "Markov Decision Process": ("Probability",), "Graphs": ("Linear Algebra",),
}


def _upstream(concept):
    """Every subject `concept` needs, directly or through other prerequisites, from the prerequisite rules."""
    from backend.prerequisites.prerequisite_detector import PrerequisiteDetector

    rules, found, pending = PrerequisiteDetector.PREREQUISITE_RULES, [], list(PrerequisiteDetector.PREREQUISITE_RULES.get(concept) or SUBJECT_NEEDS.get(concept, ()))
    while pending:
        name = pending.pop(0)
        if name not in found:
            found.append(name)
            pending.extend(rules.get(name) or SUBJECT_NEEDS.get(name, ()))
    return found


def _in_dependency_order(plan):
    """The plan with its reinstated steps moved to where the prerequisite graph puts them; the other steps keep their order. A step nothing in the plan needs goes after the plan's own subjects (the mathematics steps stay last)."""
    again = [item for item in plan if item.get("reinstated")]
    placed = [item for item in plan if not item.get("reinstated")]
    needs = {item["concept"]: set(_upstream(item["concept"])) for item in plan}
    while again:
        waiting = {item["concept"] for item in again}
        step = next((item for item in again if not needs[item["concept"]] & (waiting - {item["concept"]})), again[0])  # foundations first
        again.remove(step)
        own = next((i for i, item in enumerate(placed) if str(item["concept"]).startswith("Math: ")), len(placed))
        at = next((i for i, item in enumerate(placed) if step["concept"] in needs[item["concept"]]), own)
        placed.insert(at, step)
    return placed


def claimed_known(report):
    """The subjects the learner reported as already known for this paper (the analysis's missing_prerequisites entries that say so), in report order."""
    from backend.prerequisites.prerequisite_paths import KNOWN_REASON

    return [item["concept"] for item in report.get("missing_prerequisites", []) if item.get("reason") == KNOWN_REASON]


def _known_hours(concept):
    from backend.prerequisites.prerequisite_learning_planner import PrerequisiteLearningPlanner

    return float(PrerequisiteLearningPlanner._hours_and_source(concept, PrerequisiteLearningPlanner._needs())[0])  # the planner's own hours, also for a subject outside its curated table


def clean_hours(value):
    return isinstance(value, (int, float)) and isfinite(value)


def guarded(report):
    """True when the report's extraction confidence is low and the learner has not confirmed adapting the plan from it anyway."""
    return bool((report.get("confidence_effects") or {}).get("guard_adaptation")) and not report.get("adaptation_confirmed")


def adapted_report(report, attempts, overrides=None, profile=None):
    """The report with its learning_plan hours replaced by the adapted ones (steps carry `adapted: True` and `original_hours`; `adapted_concepts` lists them), so the calendar, plan
    text and curriculum all schedule what the learner's assessed answers call for. Without any adaptation the very same report object is returned, so nothing downstream changes."""
    if guarded(report):  # the extraction is unreliable: no plan change on its own until the learner confirms (POST /adaptive-plan/confirm)
        return report
    proposal = propose(report, attempts, overrides, None, profile)
    changed = {item["concept"]: item["hours"] for item in proposal["plan"] if item["adapted"]}
    reinstated = {item["concept"]: item["hours"] for item in proposal["plan"] if item.get("reinstated") and item["adapted"]}
    completed = {item["concept"] for item in report.get("study_progress", []) if item.get("completed")}
    own = {step["concept"] for step in report.get("learning_plan", [])}
    # a known subject planned again and since marked studied (its progress item came with the studied mark): a completed step of the plan, not a known subject again (26 Dec 2026)
    done_again = [concept for concept in claimed_known(report) if concept in completed and concept not in own and concept not in changed]
    if not changed and not done_again:
        return report
    def adapt(step):
        if step["concept"] not in changed:
            return step
        hours = changed[step["concept"]]
        return {**step, "estimated_hours": hours, "original_hours": step["estimated_hours"], "adapted": True, **({"skipped": True} if hours <= 0 else {})}

    steps = [adapt(step) for step in report.get("learning_plan", [])]
    order = [item["concept"] for item in proposal["plan"]]
    why = {a["concept"]: a["reason"] for a in proposal["adjustments"] if a["action"] == "reinstate"}
    for name in reversed([concept for concept in order if concept in reinstated]):  # each reinstated step goes right before the step that follows it in the proposal, so the schedule has the proposal's order
        if name in {s["concept"] for s in steps}:
            continue
        following = set(order[order.index(name) + 1:])
        at = next((i for i, s in enumerate(steps) if s["concept"] in following), len(steps))
        steps.insert(at, {"concept": name, "estimated_hours": reinstated[name], "original_hours": 0.0, "adapted": True, "reinstated": True, "reason": why.get(name, "")})
    before: list = []
    if done_again:  # where the proposal put it before it was studied, so its number does not change when it is ticked (27 Dec 2026)
        unticked = {**report, "study_progress": [{**item, "completed": False} if item["concept"] in done_again else item for item in report.get("study_progress", [])]}
        before = [item["concept"] for item in propose(unticked, attempts, overrides, None, profile)["plan"]]
    for name in done_again:
        following = set(before[before.index(name) + 1:]) if name in before else set()
        at = next((i for i, s in enumerate(steps) if s["concept"] in following), len(steps))
        steps.insert(at, {"concept": name, "estimated_hours": _known_hours(name), "original_hours": 0.0, "adapted": True, "reinstated": True, "studied": True,
                          "reason": "you said you know this, then your assessed answers planned it again and you marked it studied"})
    if any(s.get("reinstated") and "step" not in s for s in steps):  # a step planned again has no number of its own: number the plan again in its new order (the plan file lists by number)
        steps = [{**s, "step": i} for i, s in enumerate(steps, 1)]
    found = {**report, "learning_plan": steps, "adapted_concepts": sorted(changed)}
    if report.get("math_plan"):
        found["math_plan"] = [adapt(step) for step in report["math_plan"]]
    again = {item["concept"] for item in proposal["plan"] if item.get("studied") and item["adapted"]}
    if again:  # a studied subject planned again is not complete in this view (calendar, plan text, progress); the learner's studied list is unchanged
        found["study_progress"] = [{**item, "completed": False, "progress_percent": 0, "reinstated": True} if item["concept"] in again else item for item in report.get("study_progress", [])]
    progress = found.get("study_progress", report.get("study_progress", []))
    missing = [s["concept"] for s in steps if s.get("reinstated") and s["concept"] not in {item["concept"] for item in progress}]
    if missing:  # a known subject planned again is a step to study: it is in the progress list, unstudied, until the learner marks it studied (24 Dec 2026)
        found["study_progress"] = [*progress, *({"concept": name, "completed": False, "progress_percent": 0, "reinstated": True} for name in missing)]
    if found.get("study_progress"):  # the progress list in the plan's order, a step planned again in its place rather than last (27 Dec 2026)
        place = {step["concept"]: i for i, step in enumerate(steps)}
        found["study_progress"] = sorted(found["study_progress"], key=lambda item: place.get(item["concept"], len(place)))
    if again or missing:
        found["readiness"] = _adapted_readiness(report.get("readiness"), found["study_progress"])
    if report.get("study_time"):  # the hours, days and day-by-day schedule of the adapted plan, so the page, the plan file and the calendar give one figure
        found["study_time"] = adapted_study_time(found, report["study_time"])
    return found


def _adapted_readiness(stored, progress):
    """The report's readiness recounted over the adapted progress list: a paper is not ready to read while a step its assessed answers planned again is unstudied."""
    done = sum(bool(item.get("completed")) for item in progress)
    ready = done == len(progress)
    return {**(stored or {}), "progress_percent": round(done / len(progress) * 100) if progress else 100, "ready_to_read": ready, "completed_concepts": done, "total_concepts": len(progress),
            "status": "Ready to Read" if ready else "Preparation Required"}


def adapted_study_time(report, stored):
    """`stored` (a report's study_time) recomputed from the adapted report's own steps, exactly the steps the calendar schedules (study_calendar.plan_inputs): total, remaining and completed hours,
    the days and the day-by-day schedule at the learner's daily hours. `unadapted_hours` keeps the plan's figure before the assessed answers changed it."""
    from backend import study_calendar
    from backend.prerequisites.study_time_estimator import build_schedule

    remaining, importance, _ = study_calendar.plan_inputs(report)
    planned = study_calendar.planned_steps(report)
    daily = stored.get("daily_hours") or 3.0
    schedule = build_schedule(remaining, daily, importance)
    total, left = round(sum(s.estimated_hours for s in planned), 2), round(sum(s.estimated_hours for s in remaining), 2)
    return {**stored, "total_hours": total, "remaining_hours": left, "completed_hours": round(total - left, 2), "recommended_days": len(schedule),
            "hours_per_day": round(left / len(schedule), 1) if schedule else 0.0, "schedule": schedule,
            "step_hours": [{"concept": s.concept, "hours": s.estimated_hours} for s in planned], "unadapted_hours": stored.get("total_hours"), "adapted": True}


def overridable(session, overrides):
    """Every concept whose adaptation the learner may reject or restore: the plan's own steps (its mathematics included), whatever the proposal as it stands offers to change back (subjects planned again are not
    steps of the report), and those already overridden, so a choice can always be undone."""
    report = session.report
    offered = {a["concept"] for a in propose(report, getattr(session, "quiz_attempts", []) or [], overrides, None, profile_quiz(session))["adjustments"] if a["can_override"]}
    return {step["concept"] for step in [*report.get("learning_plan", []), *report.get("math_plan", [])]} | offered | set(overrides)


def session_report(session, adapted=True):
    """The session's report as the schedule should see it: adapted to its assessed answers and the learner's overrides unless `adapted` is False."""
    report = session.report
    return adapted_report(report, getattr(session, "quiz_attempts", []) or [], report.get("adaptive_overrides", {}), profile_quiz(session)) if adapted else report
