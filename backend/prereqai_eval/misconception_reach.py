"""Can each misconception record actually be diagnosed? A record is REACHABLE when some question of its concept offers its text as an answer option (the learner's pick is then matched to the record by
backend/tutor/misconceptions.identify). A record no option ever carries can never be diagnosed, whatever the registry says. Deterministic; counts only, no judgement of whether a record is a good misconception
(all records are AI-written and unreviewed)."""
from backend.tutor import misconceptions
from backend.tutor.diagnostic import ASKABLE, options_for, question_id


def evaluate():
    """{"records", "reachable", "unreachable": [ids], "share", "concepts", "concepts_without_reachable": [names], "questions"}."""
    seen: set[str] = set()
    questions = 0
    for concept, items in ASKABLE.items():
        if concept.startswith("Math: "):
            continue
        for number in range(1, len(items) + 1):
            questions += 1
            for option in options_for(question_id(concept, number)):
                record = misconceptions.identify(concept, option)
                if record:
                    seen.add(str(record["id"]))
    records = [str(r["id"]) for r in misconceptions.RECORDS]
    missing = sorted(set(records) - seen)
    uncovered = sorted(c for c, rows in misconceptions.BY_CONCEPT.items() if not any(r["id"] in seen for r in rows))
    return {"records": len(records), "reachable": len(seen & set(records)), "unreachable": missing, "share": len(seen & set(records)) / len(records) if records else 1.0,
            "concepts": len(misconceptions.BY_CONCEPT), "concepts_without_reachable": uncovered, "questions": questions}
