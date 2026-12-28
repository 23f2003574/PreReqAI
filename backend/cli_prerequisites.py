"""The `prerequisites` command of the PreReqAI CLI: `analyze` runs the same
workflow as POST /api/prerequisites/analyze by calling the same platform
method (PreReqAIPlatform.analyze), so the CLI and the API cannot diverge.
The platform is imported when the command runs, keeping other commands fast."""

from typing import Any, cast
import argparse
import json
import math
import os

from backend.filelock import replace_file
import signal
import sys
import threading
from pathlib import Path

from backend.study_plan_markdown import PLAN_HEADING, hours_per_day_from_plan, is_saved_plan, known_from_plan, plan_markdown, resume_mismatch_warning, studied_concepts, studied_from_plan
from backend.cli_common import EXIT_CANCELLED, EXIT_FAILURE, EXIT_LIMIT_EXCEEDED, EXIT_OK, EXIT_TIMEOUT, EXIT_USAGE


def _finite_number(value):
    """argparse type for the limit flags: a finite number. NaN/infinity are a usage
    error naming the flag (never a traceback); a value of 0 or below still reaches
    the analysis as an invalid limit and is reported at its configuration stage."""
    try:
        number = float(value)
    except ValueError:
        number = math.nan
    if not math.isfinite(number):
        raise argparse.ArgumentTypeError(f"{value!r} is not a finite number (omit the flag for no limit)")
    return number


def _hours_per_day(value):
    """argparse type for --hours-per-day: a number of hours above 0 and at most 24 (the default is 3)."""
    from backend.prerequisites.study_time_estimator import parse_hours_per_day

    try:
        return parse_hours_per_day(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from None


def _nonblank(value):
    """argparse type for flags that take a name or path: an empty or blank value (typically an unset shell variable such as
    --resume "$PLAN") is a usage error naming the flag, never silently treated as "flag not given"."""
    if not value.strip():
        raise argparse.ArgumentTypeError("must not be empty or blank (omit the flag if you do not need it)")
    return value


def add_prerequisites_parser(subparsers):
    prerequisites = subparsers.add_parser("prerequisites", help="Prerequisite Explorer: analyse a research paper PDF (start here)")
    commands = prerequisites.add_subparsers(dest="prerequisites_command", required=True, metavar="<subcommand>")
    add_prerequisites_review_parser(commands)
    add_session_commands(commands)
    add_prerequisites_profile_parser(commands)
    analyze = commands.add_parser(
        "analyze",
        help="Analyse a paper PDF into concepts, prerequisites and a learning plan",
        description="Runs the paper analysis pipeline on a PDF file (or an arXiv link, arXiv:ID, DOI or direct https PDF link, which is downloaded first) and opens a learning session in this process "
                    "(sessions are in memory and end with the command). Same workflow as POST /api/prerequisites/analyze.",
        epilog="Example: python -m backend.cli prerequisites analyze paper.pdf --json. "
               "Exit codes: 0 success; 1 analysis failed; 2 usage error; 123 a resource limit was reached; 124 an operation timed out; 130 cancelled (Ctrl-C).",
    )
    analyze.add_argument("paper", help="Path to the paper PDF, or an arXiv link / arXiv:ID, a DOI or a direct https link to a PDF (downloaded for you)")
    analyze.add_argument("--tree", action="store_true",
                         help="Also print the prerequisite tree: each paper concept expanded into what it needs "
                              "(known/covered and studied concepts are marked)")
    analyze.add_argument("--diagnose", action="store_true", dest="diagnose",
                         help="Also report per-stage durations, completed stages, warnings and run statistics "
                              "(in the --json result as `diagnostics`)")
    analyze.add_argument("--known", type=_nonblank, action="append", default=[], metavar="CONCEPT",
                         help="A concept you already know; it is left out of the study plan (repeat for several)")
    analyze.add_argument("--studied", type=_nonblank, action="append", default=[], metavar="CONCEPT",
                         help="A planned concept you have finished studying; it counts toward readiness "
                              "(repeat for several; re-run with more as you progress)")
    analyze.add_argument("--hours-per-day", type=_hours_per_day, default=None, metavar="HOURS", dest="hours_per_day",
                         help="Hours you can study per day (above 0, at most 24; default 3): sets the recommended days and the day-by-day schedule")
    analyze.add_argument("--profile", type=_nonblank, default=None, metavar="FILE",
                         help="A learner profile (JSON) that keeps the subjects you know or have studied across papers: its subjects are used "
                              "with --known/--studied (explicit values add to it) and your progress is saved to it after a successful analysis; created if missing")
    analyze.add_argument("--deadline", type=_nonblank, default=None, metavar="YYYY-MM-DD",
                         help="Finish studying by this date: prints a dated schedule and whether it is achievable (or the extra daily hours needed)")
    analyze.add_argument("--study-days", type=_nonblank, default=None, metavar="DAYS", dest="study_days",
                         help="The weekdays you can study on, such as mon,tue,wed,thu,fri (default: every day)")
    analyze.add_argument("--ics-file", type=_nonblank, default=None, metavar="PATH", dest="ics_file",
                         help="Save the dated schedule as an iCalendar (.ics) file (one event per item, from 09:00 UTC)")
    analyze.add_argument("--resume", type=_nonblank, default=None, metavar="PLAN_FILE",
                         help="Mark as studied every concept ticked in a plan saved earlier with --plan-file, "
                              "so progress carries over between runs (add --studied for newly finished concepts)")
    analyze.add_argument("--paths", action="store_true",
                         help="Show the ordered learning paths: what to study first, why each subject is needed, and a resource for it")
    analyze.add_argument("--resources", action="store_true",
                         help="Also list a curated course or article (with link) for each concept still to study")
    analyze.add_argument("--plan-file", type=_nonblank, default=None, metavar="PATH", dest="plan_file",
                         help="Also save the study plan as a Markdown checklist (studied concepts ticked, with study links) to PATH")
    add_limit_arguments(analyze)
    analyze.add_argument("--json", action="store_true", dest="as_json",
                         help="Print the workflow result envelope (status, stage, warnings, session_id, report, timings) as JSON")
    add_prerequisites_ask_parser(commands)
    commands.add_parser("tour", help="A one-minute tour of these commands (type s to skip)", description="Shows what the prerequisites commands do, one step at a time. Nothing is analysed.",
                        epilog="Example: python -m backend.cli prerequisites tour. Exit codes: 0 shown or skipped; 2 usage error.")


def _print_tree(nodes, depth):
    """The prerequisite tree as indented lines, marking concepts already known/covered or studied."""
    for node in nodes:
        marks = [mark for mark, on in (("studied", node.get("studied")), ("known or covered", node.get("satisfied"))) if on]
        print("  " * depth + "- " + node["concept"] + (f" ({', '.join(marks)})" if marks else ""))
        _print_tree(node["prerequisites"], depth + 1)


def _cli_detail(detail: str) -> str:
    """The analysis failure detail as a command-line user should read it: the shared message says "the uploaded paper" (the
    HTTP wording), but nothing was uploaded here; the learner gave a path or link. --json keeps the shared text."""
    return str(detail).replace("the uploaded paper", "the paper").replace("Upload a text-based PDF", "Use a text-based PDF")


def add_prerequisites_review_parser(commands):
    review = commands.add_parser(
        "review",
        help="List the quiz questions a learner profile has due for spaced review",
        description="Reads the learner profile (the file given to `analyze --profile`) and lists the questions due for review now, most overdue first, "
                    "and the next upcoming ones. Nothing is analysed or changed.",
        epilog="Example: python -m backend.cli prerequisites review --profile me.json. Exit codes: 0 listed; 1 the profile cannot be read; 2 usage error.",
    )
    review.add_argument("--profile", type=_nonblank, required=True, metavar="FILE", help="The learner profile file")
    review.add_argument("--limit", type=int, default=10, metavar="N", help="How many upcoming reviews to list (default 10)")
    review.add_argument("--json", action="store_true", dest="as_json", help="Print the queue as JSON")


def add_prerequisites_profile_parser(commands):
    profile = commands.add_parser(
        "profile",
        help="Show or change a learner profile file (known and studied subjects, quiz mastery)",
        description="Shows the profile, or first applies the changes given. Changes are atomic and never reset anything else; a profile that cannot be read is left as it is.",
        epilog="Example: python -m backend.cli prerequisites profile me.json --known 'Linear Algebra' --forget Calculus. Exit codes: 0 done; 1 the profile cannot be used; 2 usage error.",
    )
    profile.add_argument("file", type=_nonblank, help="The learner profile file (created when a change is made and it does not exist)")
    for flag, help_text in (("--known", "Mark a concept as known (repeat for several)"), ("--studied", "Mark a concept as studied (repeat for several)"),
                            ("--forget", "Remove a concept from known and studied (repeat for several)"), ("--forget-quiz", "Delete the quiz history of a concept (repeat for several)")):
        profile.add_argument(flag, type=_nonblank, action="append", default=[], metavar="CONCEPT", dest=flag[2:].replace("-", "_"), help=help_text)
    profile.add_argument("--json", action="store_true", dest="as_json", help="Print the profile as the portable JSON document (the export format)")


def run_prerequisites_profile(args) -> int:
    from backend import learner_profile

    notes = []
    try:
        if args.known or args.studied or args.forget or args.forget_quiz:
            _, notes = learner_profile.update_profile(args.file, args.known, args.studied, args.forget, args.forget_quiz)
        profile, problem = learner_profile.load_full(args.file)
    except learner_profile.ProfileInputError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_USAGE
    except (learner_profile.ProfileError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILURE
    if problem:
        print(f"error: {problem}", file=sys.stderr)
        return EXIT_FAILURE
    for note in notes:
        print(f"note: {note}", file=sys.stderr)
    if args.as_json:
        print(json.dumps({"format": learner_profile.FORMAT, "schema_version": learner_profile.SCHEMA_VERSION, **profile}, indent=2))
        return 0
    print(f"known: {', '.join(profile['known']) or '(none)'}")
    print(f"studied: {', '.join(profile['studied']) or '(none)'}")
    for item in learner_profile.mastery(profile["quiz"]):
        print(f"quiz: {learner_profile.describe_mastery(item)}")
    return 0


def _load_session(session_id):
    """(session, None) from PREREQAI_SESSION_DIR, or (None, message) saying why it cannot be used."""
    from backend.session import session_manager

    if session_manager._directory() is None:
        return None, "sessions are only kept on disk when PREREQAI_SESSION_DIR is set, so there is no saved session to read"
    session = session_manager.get(session_id)
    if session is None:
        return None, f"session {session_id!r} was not found" + (" (its saved file cannot be read)" if session_manager.is_unreadable(session_id) else "")
    return session, None


def add_session_commands(commands):
    readings = commands.add_parser("readings", help="List the cited works most worth reading first for a saved analysis",
                                   description="Ranks the works the paper cites by where and how often it cites them (nothing is downloaded). Same data as GET /api/session/{id}/reading-list.")
    readings.add_argument("session", type=_nonblank, help="The session id of an analysis (needs PREREQAI_SESSION_DIR)")
    readings.add_argument("--limit", type=int, default=10, help="How many works to list (default 10)")
    readings.add_argument("--json", action="store_true", dest="as_json", help="Print the API's JSON")
    evidence = commands.add_parser("evidence", help="Show the paper's own sentences behind each detected concept for a saved analysis",
                                   description="Quotes, with page, section and passage id. Same data as GET /api/session/{id}/evidence.")
    evidence.add_argument("session", type=_nonblank, help="The session id of an analysis (needs PREREQAI_SESSION_DIR)")
    evidence.add_argument("--concept", type=_nonblank, default=None, help="Only this concept")
    evidence.add_argument("--json", action="store_true", dest="as_json", help="Print the API's JSON")
    candidates = commands.add_parser("candidates", help="Show terms a saved analysis's paper uses that PreReqAI does not know (to confirm as custom concepts)",
                                     description="Candidate terms with the paper's sentence, page and section. Same data as the candidate_concepts of GET /api/session/{id}. Nothing is added by this command.")
    candidates.add_argument("session", type=_nonblank, help="The session id of an analysis (needs PREREQAI_SESSION_DIR)")
    candidates.add_argument("--json", action="store_true", dest="as_json", help="Print the candidates as JSON")
    custom = commands.add_parser("custom-concept", help="List, confirm or forget the custom concepts you added",
                                 description="Custom concepts are detected in papers analysed afterwards. They need PREREQAI_PROFILE_DIR or PREREQAI_CUSTOM_CONCEPTS. Same data as /api/custom-concepts.")
    custom.add_argument("action", choices=["list", "add", "remove", "needs", "unneeds", "verify"])
    custom.add_argument("name", nargs="?", type=_nonblank, default=None, help="The concept's name (for add and remove)")
    custom.add_argument("--alias", action="append", default=[], help="Another spelling (add only; repeatable)")
    custom.add_argument("--definition", default="", help="A short definition of your own (add only)")
    custom.add_argument("--prerequisite", default=None, help="A registry concept or subject the custom concept needs (needs and unneeds only)")
    custom.add_argument("--quote", default="", help="The paper's sentence that states it (needs only)")
    custom.add_argument("--session", type=_nonblank, default=None, help="The session id of an analysis (needs PREREQAI_SESSION_DIR): with needs, the quote is checked against that paper and the edge is stored verified; verify checks a stored edge against it")
    custom.add_argument("--json", action="store_true", dest="as_json", help="Print JSON")
    curriculum = commands.add_parser("curriculum", help="Plan several saved analyses together",
                                     description="Shared prerequisites once, known subjects left out, one paper order and one schedule. Same data as POST /api/curriculum.")
    curriculum.add_argument("sessions", nargs="+", type=_nonblank, metavar="SESSION", help="Two to ten session ids (needs PREREQAI_SESSION_DIR)")
    curriculum.add_argument("--profile", type=_nonblank, default=None, metavar="FILE", help="A learner profile file: what it knows or has studied is left out")
    curriculum.add_argument("--accept-mastered", type=_nonblank, action="append", default=[], metavar="CONCEPT", help="Leave out a concept the profile's quiz history rates mastered (repeat)")
    curriculum.add_argument("--deadline", type=_nonblank, default=None, metavar="YYYY-MM-DD")
    curriculum.add_argument("--study-days", type=_nonblank, default=None, dest="study_days", metavar="DAYS", help="Weekdays, such as mon,tue,wed,thu,fri")
    curriculum.add_argument("--hours-per-day", type=_hours_per_day, default=None, dest="hours_per_day", metavar="HOURS")
    curriculum.add_argument("--json", action="store_true", dest="as_json", help="Print the API's JSON")


def _fail(message, code=EXIT_FAILURE):
    print(f"error: {message}", file=sys.stderr)
    return code


def run_prerequisites_readings(args) -> int:
    from backend import learning_services
    from backend.api.workflow_result import success_body

    session, problem = _load_session(args.session)
    if problem:
        return _fail(problem)
    if args.limit < 1:
        return _fail("--limit must be at least 1", EXIT_USAGE)
    items = learning_services.reading_list(session, args.limit)
    if args.as_json:
        print(json.dumps(success_body("Prerequisite Reading List", "reading_list", session_id=args.session, reading_list=items), indent=2))
        return 0
    if not items:
        print("No numbered or author-year citations match the bibliography, so there is nothing to recommend.")
    for item in items:
        print(f"#{item['rank']} [{item['status']}] {item['title'] or item['reference'][:80]}" + (f" ({item['year']})" if item["year"] else ""))
        print(f"    {item['reason']}")
        if item["source"]:
            print(f"    read next with: python -m backend.cli prerequisites analyze {item['source']}")
    return 0


def run_prerequisites_candidates(args) -> int:
    session, problem = _load_session(args.session)
    if problem:
        return _fail(problem)
    found = (session.report or {}).get("candidate_concepts", [])
    if args.as_json:
        print(json.dumps({"session_id": args.session, "candidate_concepts": found}, indent=2))
        return 0
    if not found:
        print("No candidate terms: every phrase the paper defines or repeats is already a concept PreReqAI knows, or none stands out.")
    for item in found:
        where = f"p. {item['page_number']}, " if item["page_number"] else ""
        print(f"{item['term']}  ({item['reason']}; {item['mentions']} mention{'s' if item['mentions'] != 1 else ''})\n  {where}{item['section'] or 'untitled section'}: \u201c{' '.join(item['sentence'].split())}\u201d")
    return 0


def run_prerequisites_custom_concept(args) -> int:
    from backend import custom_concepts

    try:
        if args.action == "list":
            concepts, problem = custom_concepts.load()
            if problem:
                return _fail(problem)
            print(json.dumps({"concepts": concepts}, indent=2) if args.as_json else ("\n".join(f"{c['name']}" + (f" (also: {', '.join(c['aliases'])})" if c["aliases"] else "") for c in concepts) or "No custom concepts."))
            return 0
        if not args.name:
            return _fail(f"{args.action} needs the concept's name", EXIT_USAGE)
        if args.action == "add":
            entry = custom_concepts.add(args.name, args.alias, args.definition)
            print(json.dumps(entry, indent=2) if args.as_json else f"Confirmed {entry['name']}: it is detected in papers analysed from now on (it has no prerequisite rules).")
            return 0
        if args.action in ("needs", "unneeds", "verify"):
            if not args.prerequisite:
                return _fail(f"{args.action} needs --prerequisite", EXIT_USAGE)
            paper = None
            if args.session:  # the analysed paper the quote is checked against (the same check as the API's session_id)
                session, problem = _load_session(args.session)
                if session is None or getattr(session, "paper", None) is None:
                    return _fail(problem or f"session {args.session!r} has no paper", EXIT_USAGE)
                paper = session.paper
            if args.action == "verify":
                if paper is None:
                    return _fail("verify needs --session: the quote is checked against an analysed paper", EXIT_USAGE)
                edge = custom_concepts.verify_prerequisite(args.name, args.prerequisite, paper, args.session)
                print(json.dumps(edge, indent=2) if args.as_json else f"Verified: {edge['concept']} needs {edge['name']} (page {edge['page_number']}); it is part of the plan the next time a paper is analysed.")
                return 0
            if args.action == "needs":
                edge = custom_concepts.add_prerequisite(args.name, args.prerequisite, args.quote, paper=paper, session_id=args.session or "")
                print(json.dumps(edge, indent=2) if args.as_json else (f"Confirmed and verified: {edge['concept']} needs {edge['name']} (page {edge['page_number']}); it is part of the plan the next time a paper is analysed." if edge["verified"] else
                      f"Confirmed: {edge['concept']} needs {edge['name']}; it is stored as unverified, so no plan uses it until its quote is verified against a paper (pass --session, or POST /api/custom-concepts/prerequisites/verify)."))
                return 0
            if not custom_concepts.remove_prerequisite(args.name, args.prerequisite):
                return _fail(f"{args.prerequisite!r} is not a confirmed prerequisite of {args.name!r}", EXIT_USAGE)
            print(f"Removed {args.prerequisite} from the prerequisites of {args.name}.")
            return 0
        if not custom_concepts.remove(args.name):
            return _fail(f"{args.name!r} is not a confirmed custom concept", EXIT_USAGE)
        print(f"Removed {args.name}.")
        return 0
    except custom_concepts.CustomConceptError as error:
        return _fail(str(error), EXIT_USAGE)


def run_prerequisites_evidence(args) -> int:
    from backend import learning_services
    from backend.api.workflow_result import success_body

    session, problem = _load_session(args.session)
    if problem:
        return _fail(problem)
    items = learning_services.evidence(session, args.concept)
    if args.concept and not items:
        return _fail(f"{args.concept!r} is not a concept detected in this paper", EXIT_USAGE)
    if args.as_json:
        print(json.dumps(success_body("Concept Evidence", "evidence", session_id=args.session, evidence=items), indent=2))
        return 0
    for item in items:
        print(f"{item['concept']} ({item['occurrences']} mention{'s' if item['occurrences'] != 1 else ''})")
        for passage in item["passages"]:
            where = f"p. {passage['page_number']}, " if passage["page_number"] else ""
            print(f"  {where}{passage['section'] or 'untitled section'} [{passage['passage_id']}]: \u201c{' '.join(passage['sentence'].split())}\u201d")
    return 0


def run_prerequisites_curriculum(args) -> int:
    from datetime import datetime, timezone

    from backend import curriculum, learner_profile, study_calendar
    from backend.api.workflow_result import success_body
    from backend.prerequisites.study_time_estimator import parse_hours_per_day

    ids = list(args.sessions)
    if not 2 <= len(ids) <= curriculum.MAX_PAPERS or len(set(ids)) != len(ids):
        return _fail(f"name 2 to {curriculum.MAX_PAPERS} different sessions (got {len(ids)})", EXIT_USAGE)
    sessions = []
    for session_id in ids:
        session, problem = _load_session(session_id)
        if problem:
            return _fail(problem)
        sessions.append(session)
    profile = None
    if args.profile:
        profile, problem = learner_profile.load_full(args.profile)
        if problem:
            return _fail(problem)
    try:
        result = curriculum.build_curriculum(sessions, profile, datetime.now(timezone.utc).date(),
                                             study_calendar.parse_date(args.deadline, "--deadline") if args.deadline else None, parse_hours_per_day(args.hours_per_day),
                                             study_calendar.parse_weekdays(args.study_days), args.accept_mastered)
    except ValueError as error:
        return _fail(str(error), EXIT_USAGE)
    if args.as_json:
        print(json.dumps(success_body("Curriculum", "curriculum", warnings=[], **result), indent=2))
        return 0
    hours = result["hours"]
    print(f"Together: {hours['combined']}h instead of {hours['separate']}h separately ({hours['saved']}h saved: {hours['saved_by_mastery']}h known, {hours['saved_by_sharing']}h shared)")
    for paper in result["papers"]:
        print(f"{paper['position']}. {paper['title']}: {paper['reason']}")
    for link in result["citations"]["ordering"]:
        print(f"citation: {link['paper']!r} cites {link['after']!r} (reference {link['reference_number']}), so it comes after it")
    for item in result["citations"]["ambiguous"] + [{"reason": f"{title!r} is too short to match safely"} for title in result["citations"]["unmatchable"]]:
        print(f"not used: {item['reason']}")
    for hint in result["mastery_hints"]:
        print(f"hint: {hint['concept']} ({hint['hours']}h): {hint['reason']} (leave it out with --accept-mastered '{hint['concept']}')")
    for item in result["excluded"]:
        print(f"left out: {item['concept']}: {item['reason']}")
    print(f"calendar: {result['calendar']['feasibility']['message']}")
    return 0


def run_prerequisites_review(args) -> int:
    from backend import learner_profile

    queue, problem = learner_profile.review_queue(args.profile, upcoming_limit=max(1, args.limit))
    if problem:
        print(f"error: {problem}", file=sys.stderr)
        return EXIT_FAILURE
    if args.as_json:
        print(json.dumps({"status": "success", **queue}, indent=2))
        return 0
    print(f"{len(queue['due'])} question(s) due for review")
    for item in queue["due"]:
        print(f"  {item['question_id']}  ({item['concept']}, last answer {item['last_outcome']}, {item['overdue_hours']}h overdue)")
    if queue["upcoming"]:
        print("Coming up:")
        for item in queue["upcoming"]:
            print(f"  {item['question_id']}  ({item['concept']}) due {item['due']}")
    return 0


def add_limit_arguments(parser):
    parser.add_argument("--max-seconds", type=_finite_number, default=None, dest="max_seconds",
                        help="Stop the analysis once it has run this long (checked between stages; default: no limit)")
    parser.add_argument("--max-file-mb", type=_finite_number, default=None, dest="max_file_mb",
                        help="Refuse a paper file larger than this many megabytes (default: no limit)")


def _limits_from(args):
    """The AnalysisLimits the --max-seconds / --max-file-mb options ask for; None when neither is given."""
    if args.max_seconds is None and args.max_file_mb is None:
        return None
    from backend.platform import AnalysisLimits

    return AnalysisLimits(
        max_seconds=args.max_seconds,
        max_file_bytes=None if args.max_file_mb is None else _megabytes_to_bytes(args.max_file_mb),
    )


def add_prerequisites_ask_parser(commands):
    ask = commands.add_parser(
        "ask",
        help="Analyse a paper PDF and answer a question about it",
        description="Analyses the paper (as `analyze` does) and answers one question from the analysis in the same process. "
                    "Same workflow as POST /api/prerequisites/analyze followed by POST /api/session/{id}/question.",
        epilog="Example: python -m backend.cli prerequisites ask paper.pdf \"Why do I need calculus?\". "
               "No tutoring model is configured in this release: answers are built-in definitions, prerequisite reasons and study-plan figures. "
               "Exit codes: 0 success; 1 analysis or answer failed; 2 usage error.",
    )
    ask.add_argument("paper", help="Path to the paper PDF, or an arXiv link / arXiv:ID, a DOI or a direct https link to a PDF (downloaded for you)")
    ask.add_argument("question", help="The question to ask about the paper")
    ask.add_argument("--topic", type=_nonblank, default=None, metavar="CONCEPT",
                     help="Focus the answer on one concept detected in the paper (as the API's `topic` field)")
    ask.add_argument("--known", type=_nonblank, action="append", default=[], metavar="CONCEPT",
                     help="A concept you already know; it is left out of the study plan (repeat for several)")
    ask.add_argument("--studied", type=_nonblank, action="append", default=[], metavar="CONCEPT",
                     help="A planned concept you have finished studying (repeat for several)")
    ask.add_argument("--resume", type=_nonblank, default=None, metavar="PLAN_FILE",
                     help="Mark as studied every concept ticked in a plan saved with `analyze --plan-file`")
    add_limit_arguments(ask)
    ask.add_argument("--json", action="store_true", dest="as_json",
                     help="Print session_id, warnings and the answers as JSON")


def _megabytes_to_bytes(megabytes):
    """A positive limit never rounds down to 0 bytes; 0 or below stays invalid."""
    size = int(megabytes * 1024 * 1024)
    return max(1, size) if megabytes > 0 else size


def _plan_file_problem(path):
    """Why `path` cannot be written, found before the analysis runs; None when it looks writable."""
    target = Path(path)
    if target.is_dir():
        return "it is a directory"
    if not target.resolve().parent.is_dir():
        return f"the folder {target.resolve().parent} does not exist"
    if target.is_file() and target.stat().st_size:  # a mistyped path must not destroy the paper (or any other file)
        try:
            with open(target, "rb") as handle:
                head = handle.read(len(PLAN_HEADING) + 3).removeprefix(b"\xef\xbb\xbf")[:len(PLAN_HEADING)]  # an editor may add a BOM
        except OSError:
            return None  # unreadable: saving reports the real error
        if head != PLAN_HEADING.encode():
            return "it is an existing file that is not a saved study plan, and it would be overwritten"
    return None


def _save_plan(path, text):
    """Write the plan beside its target and swap it in, so a failure while saving never truncates the plan on disk:
    `--resume plan.md --plan-file plan.md` reads the same file whose ticked concepts are the learner's saved progress."""
    target = Path(path)
    temp = target.with_name(f".{target.name}.tmp")
    try:
        temp.write_text(text, encoding="utf-8")
        replace_file(temp, target)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def _apply_resume(args):
    """Add the concepts ticked in the --resume plan file to args.studied; False (after printing why) when it cannot be read."""
    if not getattr(args, "resume", None):
        return True
    try:
        with open(args.resume, encoding="utf-8-sig") as handle:  # Notepad and others save a plan with a BOM
            text = handle.read()
        if not is_saved_plan(text):
            print(f"error: {args.resume} is not a study plan saved with --plan-file (it does not start with '# Study plan:')", file=sys.stderr)
            print("  hint: pass a file written earlier with --plan-file; nothing was analysed", file=sys.stderr)
            return False
        args.resume_text = text
        args.studied = list(args.studied) + studied_from_plan(text)
        args.known = list(args.known) + known_from_plan(text)
        if getattr(args, "hours_per_day", None) is None and (saved := hours_per_day_from_plan(text)) is not None:
            args.hours_per_day = saved  # the learner's daily hours survive a resume unless --hours-per-day says otherwise
    except (OSError, UnicodeDecodeError) as exc:
        print(f"error: cannot read the saved plan {args.resume}: {getattr(exc, 'strerror', None) or exc}", file=sys.stderr)
        print("  hint: pass a file written earlier with --plan-file; nothing was analysed", file=sys.stderr)
        return False
    return True


def _plan_start(args):
    """The day the plan began: the one a --resume plan file records, else today (UTC)."""
    from datetime import datetime, timezone

    from backend.study_plan_markdown import plan_start_from_plan

    return plan_start_from_plan(getattr(args, "resume_text", "") or "") or datetime.now(timezone.utc).date().isoformat()


def _apply_calendar(args, outcome):
    """Lay the remaining plan out on dates when --deadline, --study-days or --ics-file was given: the calendar goes into the outcome (and so into --json),
    the .ics file is written next to it. A problem text (an invalid date, weekday or file) is returned, else ""."""
    if outcome.get("status") != "success" or not (args.deadline or args.study_days or args.ics_file):
        return ""
    from datetime import datetime, timezone

    from backend import study_calendar

    try:
        steps, importance, studied = study_calendar.plan_inputs(outcome["report"])
        calendar = study_calendar.build_calendar(
            steps, importance, args.hours_per_day or outcome["report"].get("study_time", {}).get("daily_hours") or 3.0, datetime.now(timezone.utc).date(),
            study_calendar.parse_weekdays(args.study_days), study_calendar.parse_date(args.deadline, "--deadline") if args.deadline else None,
            study_calendar.parse_date(_plan_start(args), "the plan's start"), studied, study_calendar.planned_steps(outcome["report"]))
        outcome["calendar"] = calendar
        if args.ics_file:
            text = study_calendar.to_ics(calendar, title=f"Study plan: {outcome['report']['paper']['title']}")
            Path(args.ics_file).write_text(text, encoding="utf-8", newline="")
    except (study_calendar.CalendarError, OSError) as error:
        return f"cannot build the study calendar: {getattr(error, 'strerror', None) or error}"
    return ""


def _same_file(first, second):
    try:
        return os.path.samefile(first, second)
    except OSError:
        return False


def _note_resume_mismatch(args, outcome):
    """Add the 'plan saved for another paper' warning to a successful outcome of a --resume run."""
    text = getattr(args, "resume_text", None)
    if text and outcome.get("status") == "success":
        warning = resume_mismatch_warning(text, outcome["report"]["paper"]["title"])
        if warning:
            outcome["warnings"] = [*(outcome.get("warnings") or []), warning]
            if getattr(args, "plan_file", None) and _same_file(args.plan_file, args.resume):  # saving would replace the other paper's progress
                outcome["warnings"].append(f"{args.plan_file} was not overwritten: it holds the plan saved for the other paper; "
                                           "pass a different --plan-file to keep both")
                args.plan_file = None


def run_prerequisites_analyze(args, platform=None) -> int:
    if args.plan_file and (problem := _plan_file_problem(args.plan_file)):
        print(f"error: cannot save the study plan to {args.plan_file}: {problem}", file=sys.stderr)
        print("  hint: choose a file path in an existing folder (for example --plan-file plan.md); nothing was analysed", file=sys.stderr)
        return EXIT_USAGE
    if not _apply_resume(args):
        return EXIT_USAGE
    if platform is None:
        try:
            from backend.platform import platform
        except ModuleNotFoundError as exc:  # a dependency from requirements.txt is not installed
            print(f"error: required package '{exc.name}' is not installed", file=sys.stderr)
            print("  hint: run `pip install -r requirements.txt` in this environment", file=sys.stderr)
            return EXIT_FAILURE
    run = None
    if getattr(args, "profile", None):
        from backend.learner_profile import ProfileRun

        run = ProfileRun(args.profile, args.known, args.studied)
        args.known, args.studied = run.known, run.studied
    limits = _limits_from(args)
    cancelled = threading.Event()
    try:  # Ctrl-C asks the analysis to stop before its next stage; a second Ctrl-C interrupts immediately
        def _on_interrupt(*_):
            cancelled.set()
            signal.signal(signal.SIGINT, signal.default_int_handler)

        previous = signal.signal(signal.SIGINT, _on_interrupt)
    except ValueError:  # not the main thread: no handler, cancellation is only available to library callers
        previous = None
    try:
        outcome = platform.analyze(args.paper, diagnostics=args.diagnose, should_cancel=cancelled.is_set, limits=limits,
                                    **({'known': args.known} if args.known else {}),
                                    **({'studied': args.studied} if args.studied else {}),
                                    **({'hours_per_day': args.hours_per_day} if args.hours_per_day is not None else {}))
    finally:
        if previous is not None:
            signal.signal(signal.SIGINT, previous)
    _note_resume_mismatch(args, outcome)
    if run is not None:
        outcome = run.finish(outcome)
    calendar_problem = _apply_calendar(args, outcome)
    was_cancelled = outcome["status"] == "cancelled"
    limit_hit = outcome["status"] == "limit_exceeded"
    timed_out = outcome["status"] == "timeout"
    failed = outcome["status"] != "success"
    if args.as_json:
        print(json.dumps(outcome, indent=2))  # already plain JSON, in the order the API returns it (timings in stage order)
    elif timed_out:
        print(f"error: timed out at stage '{outcome['stage']}': {outcome['detail']}", file=sys.stderr)
        print(f"  hint: {outcome['hint']}", file=sys.stderr)
    elif limit_hit:
        print(f"error: limit exceeded: {outcome['detail']}", file=sys.stderr)
        print(f"  hint: {outcome['hint']}", file=sys.stderr)
    elif was_cancelled:
        print("cancelled: analysis stopped before it finished; nothing was kept", file=sys.stderr)
    elif failed:
        print(f"error: analysis failed at stage '{outcome['stage']}': {_cli_detail(outcome['detail'])}", file=sys.stderr)
        if outcome["hint"]:
            print(f"  hint: {_cli_detail(outcome['hint'])}", file=sys.stderr)
        if args.diagnose:
            info = outcome["diagnostics"]
            # failed_after is the last stage that finished; failed_stage is the one that broke (the next, never completed)
            broke = f"; failed in stage '{info['failed_stage']}'" if info.get("failed_stage") else ""
            print(f"  diagnostics: {len(info['completed_stages'])} stages completed; failed after "
                  f"{info['failed_after'] or 'the start'}{broke}; {info['total_seconds']:.3f}s elapsed", file=sys.stderr)
    if not args.as_json and args.diagnose and (timed_out or limit_hit or was_cancelled):
        info = outcome["diagnostics"]
        print(f"  diagnostics: {len(info['completed_stages'])} stages completed; stopped after "
              f"{info['stopped_after'] or 'the start'}", file=sys.stderr)
    if calendar_problem:
        print(f"error: {calendar_problem}", file=sys.stderr)
        return EXIT_USAGE
    if not args.as_json and not failed:
        report = outcome["report"]
        print(f"Analysed '{report['paper']['title']}' (session {outcome['session_id']})")
        # missing_prerequisites lists every prerequisite checked; only unsatisfied ones are missing
        missing = [item["concept"] for item in report["missing_prerequisites"] if not item.get("satisfied")]
        satisfied = [item for item in report["missing_prerequisites"] if item.get("satisfied")]
        known = sum(1 for item in satisfied if str(item.get("reason", "")).startswith("Already known"))  # the learner's own --known
        covered = len(satisfied) - known
        explained = [text for count, text in ((covered, f"{covered} covered in the paper"), (known, f"{known} marked known") ) if count]
        if outcome.get("calendar"):
            calendar = outcome["calendar"]
            print(f"  calendar: {calendar['feasibility']['message']}" + (f" Saved {args.ics_file}." if args.ics_file else ""))
            for missed in calendar["missed_sessions"]:  # work the plan scheduled for days that have passed and that is not done: it is laid out again from today
                print(f"  missed: {missed['concept']} {missed['hours']:g}h planned for {missed['date']}, now scheduled for {missed['moved_to'] or 'a later day'}")
        print(f"  concepts: {len(report['concepts'])}  prerequisites: {len(report['prerequisites'])}  "
              f"missing: {len(missing)}" + (f" ({', '.join(explained)})" if explained else ""))
        terms = report.get("not_analysed_terms") or []
        if terms:  # defined in the paper but outside the registry: say so, or the summary reads as a complete analysis
            more = report["not_analysed_total"] - len(terms)
            print(f"  not analysed (detected but unsupported, so no prerequisites for them): {', '.join(terms)}" + (f" and {more} more" if more > 0 else ""))
        done = studied_concepts(report)
        if report["learning_plan"]:  # one line: what to study, in order (the summary stays at most 5 lines)
            print("  study plan: " + " -> ".join(
                f"{step['step']}. {step['concept']} ({step['estimated_hours']}h" + (", studied)" if step["concept"] in done else ")")
                for step in report["learning_plan"]))
        elif missing:
            print("  study first: " + ", ".join(missing))
        readiness, study_time = report.get("readiness"), report.get("study_time")  # readiness, difficulty, preparation time
        if readiness and study_time:
                ready = (f"{readiness['completed_concepts']}/{readiness['total_concepts']} concepts ready"
                         if readiness["total_concepts"] else "no concepts left to study")
                print(f"  readiness: {readiness['status']} ({ready}); "
                  f"difficulty: {report['paper_difficulty']['level']}; "
                  f"preparation: ~{study_time['total_hours']}h "
                  + (f"in total, {study_time['recommended_days']} {'day' if study_time['recommended_days'] == 1 else 'days'} to go ({left}h left)"
                     if done and (left := sum(step["estimated_hours"] for step in report["learning_plan"] if step["concept"] not in done)) != study_time["total_hours"]
                     else f"over {study_time['recommended_days']} {'day' if study_time['recommended_days'] == 1 else 'days'}"))
        if args.resources:
            order = {step["concept"]: step["step"] for step in report["learning_plan"]}  # list them in study order
            pending = sorted((item for item in report.get("learning_resources", []) if item["concept"] not in done),
                             key=lambda item: order.get(item["concept"], len(order) + 1))
            if pending:
                print("  resources:")
                for item in pending:
                    print(f"    {item['concept']}: {item['title']} ({item['provider']}, ~{item['estimated_hours']}h) {item['url']}")
            elif report.get("learning_resources"):
                print("  resources: none left to study")
            else:
                print("  resources: none available for this paper's concepts")
        if getattr(args, "paths", False):
            paths = report.get("study_paths") or {}
            combined = paths.get("combined") or []
            print("  learning paths (foundations first):" if combined else "  learning paths: nothing left to study")
            for item in combined:
                needed = ", ".join([*item["direct_for"], *(f"{n} (through other prerequisites)" for n in item["transitive_for"])])
                resource = item["resource"]
                print(f"    {item['order']}. {item['concept']} (~{item['estimated_hours']}h): needed by {needed}" + (f"; {resource['title']} {resource['url']}" if resource else ""))
            if paths.get("excluded"):
                print("    skipped: " + ", ".join(f"{e['concept']} ({e['why']})" for e in paths["excluded"]))
            for text in paths.get("problems") or []:
                print(f"    note: {text}")
        plan = (report.get("personalised_plan") or {}) if run is not None else {}
        if plan:
            work = plan["workload"]
            print(f"  for you (learner profile {args.profile}): {work['remaining_hours']}h left of {work['without_your_knowledge_hours']}h for a newcomer "
                  f"(known {work['known_hours']}h, studied {work['studied_hours']}h), about {work['remaining_days']} days")
            for item in plan["covered"]:
                print(f"    covered: {item['concept']} ({item['status']}, from {item['from']})")
            for item in plan["outstanding"]:
                print(f"    {item['priority']}. {item['concept']} (~{item['estimated_hours']}h{', an estimate' if item['hours_source'] == 'estimated' else ''}): {item['why']}")
        if args.tree:
            tree = report.get("prerequisite_tree") or []
            print("  prerequisite tree:" if tree else "  prerequisite tree: no concept of this paper has prerequisites")
            _print_tree(tree, 2)
        timings = outcome["timings"]
        if timings:
            slowest, seconds = max(timings.items(), key=lambda item: item[1])
            print(f"  time: {sum(timings.values()):.2f}s (slowest stage: {slowest} {seconds:.2f}s)")
        for warning in outcome["warnings"]:
            print(f"  warning: {warning}")
        confidence = (report or {}).get("extraction_confidence")
        if confidence and confidence["level"] == "low":  # nothing is printed for a paper that extracted normally or with only minor gaps (the report and page list them)
            print(f"  extraction confidence: {confidence['level']}. {confidence['note']}")
            for item in confidence["warnings"]:
                print(f"    {item['signal']}: {item['message']}" + (f" {item['action']}" if item["action"] else ""))
        if args.diagnose:
            info = outcome["diagnostics"]
            print(f"Diagnostics: {info['status']} at stage {info['stage']}; {len(info['completed_stages'])} stages, "
                  f"{info['total_seconds']:.3f}s total")
            # the slowest stages that took measurable time; 0.000s entries are noise (--json keeps every stage)
            slowest = sorted(info["stage_seconds"].items(), key=lambda item: -item[1])
            shown = [(name, seconds) for name, seconds in slowest[:5] if round(seconds, 3) > 0]
            for name, seconds in shown:
                print(f"  {name}: {seconds:.3f}s")
            if len(slowest) > len(shown):
                print(f"  ({len(slowest) - len(shown)} faster stages not shown; --json has every stage's timing)")
            print("  statistics: " + ", ".join(f"{key}={value}" for key, value in info["statistics"].items()))
    if args.plan_file and not failed:  # also with --json, where stdout stays the JSON envelope only
        try:
            _save_plan(args.plan_file, plan_markdown(outcome["report"], _plan_start(args)))
            if not args.as_json:
                print(f"  plan saved: {args.plan_file}")
        except OSError as exc:
            print(f"error: could not save the study plan to {args.plan_file}: {exc.strerror or exc}", file=sys.stderr)
            print("  hint: the analysis succeeded; fix the path or permissions and re-run with the same options", file=sys.stderr)
            return EXIT_FAILURE
    if timed_out:
        return EXIT_TIMEOUT
    if limit_hit:
        return EXIT_LIMIT_EXCEEDED
    return EXIT_CANCELLED if was_cancelled else (EXIT_FAILURE if failed else EXIT_OK)


def _ask_failed(args, code, envelope, *lines):
    """A failed `ask`: with --json the failure envelope (the one `analyze --json` and the HTTP API return) goes to stdout so a
    script reading stdout always gets JSON; otherwise the readable lines go to stderr as before."""
    if args.as_json:
        if callable(envelope):  # built only now: the module that builds it needs fastapi, which a failing text run never loads
            from backend.api.workflow_result import failure_body

            envelope = envelope(failure_body)
        print(json.dumps(envelope, indent=2))
    else:
        for line in lines:
            print(line, file=sys.stderr)
    return code


def run_prerequisites_ask(args, platform=None) -> int:
    """Analyse the paper, then answer the question from that session; the same two calls the HTTP API makes."""
    import dataclasses

    if not args.question.strip():
        return _ask_failed(args, EXIT_USAGE, lambda failure_body: failure_body("input", "The question must not be empty.", hint="Pass the question as the second argument."),
                           "error: the question must not be empty")
    from backend.api.session_routes import MAX_QUESTION_CHARS

    if len(args.question) > MAX_QUESTION_CHARS:
        message = f"the question is too long ({len(args.question)} characters; the limit is {MAX_QUESTION_CHARS})"
        return _ask_failed(args, EXIT_USAGE, lambda failure_body: failure_body("input", message.capitalize() + ".", hint="Shorten the question."), f"error: {message}")
    if not _apply_resume(args):
        return EXIT_USAGE
    if platform is None:
        try:
            from backend.platform import platform
        except ModuleNotFoundError as exc:
            print(f"error: required package '{exc.name}' is not installed", file=sys.stderr)
            print("  hint: run `pip install -r requirements.txt` in this environment", file=sys.stderr)
            return EXIT_FAILURE
    outcome = platform.analyze(args.paper, limits=_limits_from(args), known=args.known, studied=args.studied)
    _note_resume_mismatch(args, outcome)
    if outcome["status"] in ("limit_exceeded", "timeout"):  # same wording and exit codes as `analyze`
        return _ask_failed(args, EXIT_LIMIT_EXCEEDED if outcome["status"] == "limit_exceeded" else EXIT_TIMEOUT, outcome,
                           f"error: {'limit exceeded' if outcome['status'] == 'limit_exceeded' else 'timed out'}: {outcome['detail']}",
                           f"  hint: {outcome['hint']}")
    if outcome["status"] != "success":
        return _ask_failed(args, EXIT_FAILURE, outcome, f"error: analysis failed at stage '{outcome['stage']}': {_cli_detail(outcome['detail'])}",
                           *([f"  hint: {_cli_detail(outcome['hint'])}"] if outcome.get("hint") else []))
    from backend.session import TutorMode, session_manager

    session = session_manager.get(outcome["session_id"])
    from backend.api.session_routes import resolve_topic

    topic, problem = resolve_topic(session, getattr(args, "topic", None))
    if problem:
        return _ask_failed(args, EXIT_USAGE, lambda failure_body: failure_body("input", f"Unknown topic: {args.topic!r}", hint=problem),
                           f"error: unknown topic: {args.topic!r}", f"  hint: {problem}")
    try:
        result = platform.learning.answer(session=session, paper=cast(Any, session).paper, question=args.question,
                                          mode=TutorMode.INTUITION, topic=topic)
    except Exception as exc:  # same envelope idea as the API: one readable line, never a traceback
        return _ask_failed(args, EXIT_FAILURE, lambda failure_body, exc=exc: failure_body("question", f"Failed to answer the question: {exc}", error=exc),
                           f"error: failed to answer the question: {exc}")
    responses = [dataclasses.asdict(r) for r in result.get("responses") or []]
    if not responses:  # exit 0 with nothing printed would look like an answer that was simply empty
        hint = "rephrase the question, or name a concept from the study plan (see `analyze`)"
        return _ask_failed(args, EXIT_FAILURE, lambda failure_body: failure_body("question", "No answer was produced for the question.", hint=hint),
                           "error: no answer was produced for the question", f"  hint: {hint}")
    from backend.tutor.rule_based_tutor import ANSWERABLE_HINT

    placeholder = any("tutoring model has not yet been configured" in r["answer"] for r in responses)
    warning = ("No tutoring model is configured in this release: the answer is a placeholder. " + ANSWERABLE_HINT
               if placeholder else
               "No tutoring model is configured in this release: answers are built-in definitions, prerequisite reasons and study-plan figures, not generated explanations.")
    warnings = [*(outcome.get("warnings") or []), warning]  # e.g. a --known name that is not in the plan
    if args.as_json:
        print(json.dumps({"status": "success", "session_id": outcome["session_id"], "question": args.question,
                          "responses": responses, "warnings": warnings}, indent=2))
        return EXIT_OK
    for response in responses:
        print(response["answer"])
    if responses and responses[0]["supporting_concepts"]:
        print("  concepts: " + ", ".join(responses[0]["supporting_concepts"]))
    for line in warnings:
        print(f"  warning: {line}")
    return EXIT_OK
