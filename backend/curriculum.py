"""A curriculum over several analysed papers: one deduplicated prerequisite plan, a sensible paper order and one combined schedule.

Each paper's study plan (from its session's report) lists the subjects the learner still has to study, the paper's mathematics included (the steps its calendar schedules). Here those plans are merged: a subject several papers
need appears once, subjects the learner already knows or has studied (in the session, or in the learner profile) are left out, and the remaining work is
laid out once, paper by paper. The next paper is always the one whose still-unscheduled prerequisites cost the fewest extra hours (ties: fewer total hours, then the title, then
the session id), so shared groundwork comes first and cheap papers are not held up by expensive ones; inside a paper the plan's own order (essential subjects first,
never before something they depend on) is kept. The deadline, weekdays and hours per day go through the same calendar as a single paper (study_calendar.py).
Sessions are only read: nothing here changes a session, its report, its quiz history or the profile."""
from typing import Any
from copy import deepcopy
from types import SimpleNamespace

from backend import study_calendar
from backend.learner_profile import key, mastered as profile_mastered
from backend.prerequisites.study_time_estimator import schedule_order

MAX_PAPERS = 10


def _paper_view(session, adapted=True):
    """What the curriculum needs of one session: its title, remaining plan steps with importance, and the concepts it already counts as done."""
    report = session.report or {}
    if adapted and report:
        from backend import adaptive_plan

        report = adaptive_plan.session_report(session)  # hours adapted to the paper's assessed answers
    importance = {item["concept"]: item.get("importance") for item in report.get("missing_prerequisites", [])}
    done = {item["concept"] for item in report.get("study_progress", []) if item.get("completed")}
    known = {item["concept"] for item in report.get("missing_prerequisites", []) if str(item.get("reason", "")).startswith("Already known")}
    # a subject the learner called known but the session's assessed answers planned again (adaptive_plan reinstates it) is to be studied, not known, in the adapted view (24 Dec 2026)
    known -= {step["concept"] for step in report.get("learning_plan", []) if step.get("reinstated")}
    # the calendar's own steps: the plan's subjects and then the paper's mathematics, without the ones the learner showed mastery of
    steps = [SimpleNamespace(concept=step.concept, estimated_hours=float(step.estimated_hours)) for step in study_calendar.planned_steps(report)]
    return {"session_id": session.session_id, "title": (report.get("paper") or {}).get("title") or session.paper_title or session.session_id,
            "steps": steps, "importance": importance, "done": done, "known": known}


def build_curriculum(sessions, profile=None, today=None, deadline=None, hours_per_day=3.0, weekdays=None, accept_mastered=(), adapted=True):
    """The curriculum for `sessions` (LearningSession objects, 1 to MAX_PAPERS) as a plain dict. `profile` is {"known": [...], "studied": [...], "quiz": {...}}
    or None. `today` is a date (required when the calendar is wanted); with it the combined schedule and its feasibility are included. Sessions are not changed."""
    views = [_paper_view(session, adapted) for session in sessions]
    profile = deepcopy(profile) if profile else {"known": [], "studied": [], "quiz": {}}
    mastered = {key(name): ("known in your learner profile" if name in profile["known"] else "studied, according to your learner profile")
                for name in (*profile["known"], *profile["studied"])}
    for view in views:
        for name in view["done"]:
            mastered.setdefault(key(name), f"already studied in the analysis of {view['title']!r}")
        for name in view["known"]:  # a subject the learner called known in one paper's analysis is known for every paper
            mastered.setdefault(key(name), f"marked known in the analysis of {view['title']!r}")
    # Quiz mastery kept in the profile is a hint, never a decision: a concept is left out only when the learner names it in `accept_mastered`.
    quiz_mastery = {key(name): info for name, info in profile_mastered(profile.get("quiz", {})).items()}
    for name in accept_mastered:
        if key(name) in quiz_mastery:
            mastered.setdefault(key(name), "you accepted your quiz mastery of it (your learner profile rates it mastered)")
    hours: dict[str, Any] = {}
    needed_by: dict[str, Any] = {}
    excluded: dict[str, Any] = {}
    separate = 0.0
    for view in views:
        own = [step for step in view["steps"] if step.concept not in view["done"]]
        separate += sum(step.estimated_hours for step in own)
        view["remaining"] = [step for step in own if key(step.concept) not in mastered]
        for step in own:
            hours.setdefault(step.concept, step.estimated_hours)
            if key(step.concept) in mastered:
                excluded.setdefault(step.concept, {"concept": step.concept, "hours_saved": step.estimated_hours, "reason": mastered[key(step.concept)]})
            else:
                needed_by.setdefault(step.concept, []).append(view["title"])
    hints = [{"concept": name, "hours": hours[name], "papers": needed_by[name], "reason": f"your learner profile rates {name} mastered ({quiz_mastery[key(name)]['knew']} of "
             f"{quiz_mastery[key(name)]['attempts']} answers correct over {quiz_mastery[key(name)]['questions']} different questions); it is still in the plan until you accept that"}
             for name in sorted(needed_by) if key(name) in quiz_mastery]
    scheduled: set[Any] = set()
    order = []
    papers: list[Any] = []
    pending = list(views)
    from backend import paper_citations

    cites = paper_citations.find_links(views, sessions)
    circle_of = {paper: index for index, group in enumerate(cites["cycles"]) for paper in group}
    needs: dict[str, Any] = {}  # a paper after the papers it cites (links inside a circle of papers citing each other are not used)
    for link in cites["links"]:
        if circle_of.get(link["citing"], -1) != circle_of.get(link["cited"], -2):
            needs.setdefault(link["citing"], []).append(link)
    placed = set()
    while pending:
        def extra(view):
            return sum(step.estimated_hours for step in view["remaining"] if step.concept not in scheduled)

        waiting = {view["session_id"] for view in pending}
        ready = [view for view in pending if not any(link["cited"] in waiting for link in needs.get(view["session_id"], []))] or pending
        pick = min(ready, key=lambda view: (round(extra(view), 6), round(sum(s.estimated_hours for s in view["remaining"]), 6), view["title"], view["session_id"]))
        pending.remove(pick)
        placed.add(pick["session_id"])
        new = [step for step in schedule_order(pick["remaining"], pick["importance"]) if step.concept not in scheduled]
        shared = [step.concept for step in pick["remaining"] if step.concept in scheduled]
        scheduled.update(step.concept for step in new)
        order.extend(new)
        position = len(papers) + 1
        why = [f"Paper {position}: {pick['title']!r} needs {round(sum(s.estimated_hours for s in new), 2)} h of prerequisites not yet scheduled"
               + (f" ({', '.join(step.concept for step in new)})" if new else "")]
        if shared:
            why.append(f"it shares {', '.join(shared)} with the papers before it, so that groundwork is not repeated")
        for link in needs.get(pick["session_id"], []):
            why.append(f"it cites {link['cited_title']!r} (its reference {link['reference_number']}{'' if link['method'] == 'title' else ', matched by ' + link['method'].replace('_', ' ')}), which is placed before it" if link["cited"] in placed else f"it cites {link['cited_title']!r}")
        if not pick["remaining"]:
            why.append("nothing is left to study for it: you can read it now")
        papers.append({"position": position, "session_id": pick["session_id"], "title": pick["title"], "new_prerequisites": [step.concept for step in new],
                       "shared_prerequisites": shared, "cites": [link["cited_title"] for link in needs.get(pick["session_id"], [])], "extra_hours": round(sum(step.estimated_hours for step in new), 2), "reason": "; ".join(why) + "."})
    order = _foundations_first(order, papers)
    combined = round(sum(step.estimated_hours for step in order), 2)
    after_mastery = round(sum(step.estimated_hours for view in views for step in view["remaining"]), 2)  # each paper's own plan, less what you know, before sharing
    result = {
        "papers": papers,
        "shared_prerequisites": [{"concept": name, "hours": hours[name], "papers": titles,
                                  "reason": f"{name} is needed by {len(titles)} papers ({'; '.join(titles)}) and is studied once"}
                                 for name, titles in sorted(needed_by.items(), key=lambda item: (-len(item[1]), item[0])) if len(titles) > 1],
        "citations": {**cites, "ordering": [{"paper": link["citing_title"], "after": link["cited_title"], "reference_number": link["reference_number"], "evidence": link["evidence"], "method": link["method"]}
                                              for links in needs.values() for link in links]},
        "shared_references": dict(zip(("references", "totals"), paper_citations.shared_references(sessions))),
        "excluded": sorted(excluded.values(), key=lambda item: item["concept"]),
        "mastery_hints": hints,
        "steps": [{"concept": step.concept, "hours": step.estimated_hours} for step in order],
        "hours": {"separate": round(separate, 2), "after_mastery": after_mastery, "combined": combined, "saved": round(separate - combined, 2),
                  "saved_by_mastery": round(separate - after_mastery, 2), "saved_by_sharing": round(after_mastery - combined, 2)},
    }
    if today is not None:
        result["calendar"] = study_calendar.build_calendar(order, {}, hours_per_day, today, weekdays, deadline)
    return result


def _foundations_first(order, papers):
    """`order` with every step placed after the subjects it needs (adaptive_plan._upstream: the prerequisite rules and SUBJECT_NEEDS that each paper's own order follows). The paper order
    is kept; a subject a later paper brings that an earlier paper's step needs is moved up to just before the first step that needs it, into that paper's part, and the papers'
    `new_prerequisites`, `extra_hours` and `reason` say so. Each paper's own order already satisfies the graph, so only steps of different papers move."""
    from backend.adaptive_plan import _upstream

    names = {step.concept for step in order}
    needs = {step.concept: [n for n in _upstream(step.concept) if n in names] for step in order}
    by_name = {step.concept: step for step in order}
    owner = {concept: paper["position"] for paper in papers for concept in paper["new_prerequisites"]}
    result: list = []
    placed: set = set()
    moved: list = []

    def place(step, dependent=None):
        if step.concept in placed:
            return
        placed.add(step.concept)  # (a cycle in the rules cannot recurse forever)
        for name in sorted(needs[step.concept], key=[s.concept for s in order].index):
            if name not in placed:
                place(by_name[name], step.concept)
        if dependent is not None and owner.get(step.concept) != owner.get(dependent):
            moved.append((step.concept, dependent))
        result.append(step)

    for step in order:
        place(step)
    for concept, dependent in moved:
        source, target = papers[owner[concept] - 1], papers[owner[dependent] - 1]
        hours = by_name[concept].estimated_hours
        source["new_prerequisites"].remove(concept)
        source["extra_hours"] = round(source["extra_hours"] - hours, 2)
        source["reason"] = source["reason"].rstrip(".") + f"; {concept} is studied earlier, with paper {target['position']}, because {dependent} needs it."
        at = target["new_prerequisites"].index(dependent) if dependent in target["new_prerequisites"] else len(target["new_prerequisites"])
        target["new_prerequisites"].insert(at, concept)
        target["extra_hours"] = round(target["extra_hours"] + hours, 2)
        target["reason"] = target["reason"].rstrip(".") + f"; {concept} (from paper {source['position']}) is studied here first, because {dependent} needs it."
        owner[concept] = target["position"]
    return result
