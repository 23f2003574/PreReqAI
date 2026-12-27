"""The study plan as a Markdown checklist; shared by `analyze --plan-file` and GET /api/session/{id}/plan."""

import re


PLAN_HEADING = "# Study plan:"  # how every saved plan starts; --plan-file only overwrites files that start with it


def _one_line(text):
    """PDF metadata can hold line breaks; one in a title would start a fake line (even a ticked checklist item)."""
    return " ".join(str(text).split())


def studied_concepts(report):
    """The concepts a report's study_progress marks as studied; the one definition the plan, the CLI summary and the API share."""
    return {item["concept"] for item in report.get("study_progress", []) if item.get("completed")}


def plan_markdown(report, start=None):
    done = studied_concepts(report)
    links = {item["concept"]: item for item in report.get("learning_resources", [])}
    reasons = {item["concept"]: item["justification"] for item in report.get("prerequisite_justifications", [])}
    lines = [f"{PLAN_HEADING} {_one_line(report['paper']['title'])}", ""]
    if start:  # the day the plan began, so a later --resume can tell which scheduled days were missed
        lines += [f"Plan started: {start}", ""]
    steps = report["learning_plan"]
    maths_steps = [step for step in report.get("math_plan") or [] if str(step.get("concept", "")).startswith("Math: ")]  # ticked like the others, so a saved plan keeps them
    if steps:
        from backend import study_calendar

        remaining, _, _ = study_calendar.plan_inputs(report)  # the same steps the calendar schedules: the plan's own and its mathematics
        left = round(sum(step.estimated_hours for step in remaining), 2)
        maths = round(sum(step.estimated_hours for step in remaining if str(step.concept).startswith("Math: ")), 2)
        ticked = sum(step["concept"] in done for step in steps) + sum(step["concept"] in done for step in maths_steps)
        lines += [f"{ticked} of {len(steps) + len(maths_steps)} studied, about {left:g}h left" + (f" ({maths:g}h of it mathematics)." if maths else "."), ""]
    from backend.platform.prereqai_platform import KNOWN_REASON

    again = {step["concept"] for step in steps if step.get("reinstated")}  # called known, then planned again by the learner's assessed answers: to be studied, not known (24 Dec 2026)
    known = [item["concept"] for item in report.get("missing_prerequisites", []) if item.get("reason") == KNOWN_REASON and item["concept"] not in again]
    if known:  # kept in the file so `--resume` does not put concepts the learner already knows back into the plan
        lines += [f"Already known: {'; '.join(_one_line(name) for name in known)}", ""]
    study_time = report.get("study_time") or {}
    if study_time.get("schedule"):  # day by day, essential subjects first; plain lines (no tick boxes), so --resume ignores them
        days = study_time["schedule"]
        lines += [f"Daily schedule ({study_time['daily_hours']:g}h per day, {len(days)} day{'s' if len(days) != 1 else ''}):", ""]
        lines += [f"- Day {day['day']} ({day['hours']:g}h): " + "; ".join(f"{_one_line(item['concept'])} {item['hours']:g}h" for item in day["items"])
                  for day in days]
        lines.append("")
    elif study_time and study_time.get("daily_hours", 3.0) != 3.0:  # everything studied: keep the learner's setting for a later resume
        lines += [f"Daily schedule ({study_time['daily_hours']:g}h per day, 0 days):", ""]
    for position, step in enumerate(steps, 1):
        concept = step["concept"]
        line = f"- [{'x' if concept in done else ' '}] {step.get('step', position)}. {_one_line(concept)} (~{step['estimated_hours']}h)"
        if concept in links:
            line += f" - [{_one_line(links[concept]['title'])}]({links[concept]['url']})"
        lines.append(line)
        if reasons.get(concept):  # why this paper needs it, so the checklist is not just a list of course names
            lines.append(f"  - Why: {_one_line(reasons[concept])}")
        if step.get("reinstated") and step.get("reason"):  # why a subject the learner had set aside is planned again
            lines.append(f"  - Planned again: {_one_line(step['reason'])}")
    for step in maths_steps:
        lines.append(f"- [{'x' if step['concept'] in done else ' '}] {_one_line(step['concept'])} (~{step['estimated_hours']}h)")
    if not report["learning_plan"] and not maths_steps:
        lines.append("Nothing left to study: no planned prerequisites.")
    return "\n".join(lines) + "\n"


# The concept ends at its hours note "(~10h)", at a parenthesised hours note of another form (a hand-edited "(about 10 h)", "(10 hours)"), at the
# study link " - [title](url)", or at the end of the line: a ticked step must not lose its progress because the note was edited.
_TICKED = re.compile(
    # a "-", "*", "+" or ordered ("1." / "1)") list marker, the tick, an optional step number ("1." or "1)"), then the concept
    r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]+\[[xX]\][ \t]+(?:\d+[.)][ \t]+)?(\S.*?)"
    r"(?=[ \t]+\((?:~|about|approx|around|\d)|[ \t]+-[ \t]+\[|[ \t]+[\u2014\u2013-][ \t]+~?\d|[ \t]*$)",
    re.MULTILINE,
)

def is_saved_plan(text):
    """Whether `text` is a plan written by plan_markdown (a leading BOM or blank lines from an editor are ignored). The one
    check behind every resume surface: any other file would restore no progress at all, silently."""
    return text.lstrip("\ufeff \t\r\n").startswith(PLAN_HEADING)


def studied_from_plan(text):
    """The concepts ticked in a checklist written by plan_markdown, so a saved plan can restore progress."""
    return [match.group(1).strip() for match in _TICKED.finditer(text)]


_KNOWN = re.compile(r"^[ \t]*Already known:[ \t]*(.+)$", re.MULTILINE | re.IGNORECASE)


def known_from_plan(text):
    """The concepts a plan written by plan_markdown records as already known to the learner. A hand-edited line may separate
    names with commas, as the `--known` flag does."""
    match = _KNOWN.search(text)
    return [name.strip() for name in re.split(r"[;,]", match.group(1)) if name.strip()] if match else []


_DAILY = re.compile(r"^[ \t]*Daily schedule \(([0-9.]+)h per day", re.MULTILINE)


def hours_per_day_from_plan(text):
    """The daily study hours a plan written by plan_markdown was built for, or None when it records none or an unusable value."""
    match = _DAILY.search(text)
    try:
        from backend.prerequisites.study_time_estimator import parse_hours_per_day
        return parse_hours_per_day(match.group(1)) if match else None
    except ValueError:
        return None


def resume_mismatch_warning(plan_text, paper_title):
    """A warning when a resumed plan was saved for another paper than the one analysed now (its studied and known concepts
    still apply, but a wrong file should not go unnoticed); None when the titles match."""
    first = plan_text.lstrip("\ufeff \t\r\n").splitlines()[0] if is_saved_plan(plan_text) else ""
    saved = _one_line(first[len(PLAN_HEADING):]) if first else ""
    if saved and saved.casefold() != _one_line(paper_title).casefold():
        return f"The resumed plan was saved for '{saved}', not '{_one_line(paper_title)}'; its studied and known concepts were applied anyway."
    return None


_START = re.compile(r"^Plan started:[ \t]*(\d{4}-\d{2}-\d{2})[ \t]*$", re.MULTILINE)


def plan_start_from_plan(text):
    """The "Plan started: YYYY-MM-DD" date of a saved plan, or None for one saved before the line existed."""
    found = _START.search(text)
    return found.group(1) if found else None
