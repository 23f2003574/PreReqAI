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


def distractor_validity():
    """{"questions", "borrowed_true", "without_misconception", "nondeterministic"} over the non-math questions: how many offer a wrong option that is another question's keyed (true) answer, how many offer no misconception
    record among their options, and how many give a different option list on a second call (never: the options are fixed by hashes). Counts only; whether a record is a good misconception is not judged here."""
    keyed = {" ".join(str(q["answer"]).lower().split()) for items in ASKABLE.values() for q in items}
    out = {"questions": 0, "borrowed_true": 0, "without_misconception": 0, "nondeterministic": 0}
    for concept, items in ASKABLE.items():
        if concept.startswith("Math: "):
            continue
        for number, item in enumerate(items, start=1):
            identifier = question_id(concept, number)
            options = options_for(identifier)
            wrong = [o for o in options if o != item["answer"]]
            out["questions"] += 1
            out["borrowed_true"] += any(" ".join(o.lower().split()) in keyed for o in wrong)
            out["without_misconception"] += not any(misconceptions.identify(concept, o) for o in wrong)
            out["nondeterministic"] += options != options_for(identifier)
    return out


def _topic_terms(text):
    from backend.session.context_retriever import _terms

    return {term[:5] for term in _terms(text)}


def distractor_relevance():
    """{"questions", "wrong_options", "foreign", "foreign_floor", "names_other_concept", "topical", "topical_share", "foreign_topical"} over the non-math questions. foreign: wrong options that are not a record of the
    question's own concept; foreign_floor: the fewest foreign options possible with the records that exist (a concept with two records needs one more option per question), so foreign - foreign_floor is what selection could still
    remove. names_other_concept: wrong options that name a registry concept other than the question's (a learner can rule such an option out by its subject alone). topical: wrong options that share a content term
    (five-letter stem) with the question, its answer or its concept's name. Counts only, over AI-written unreviewed records."""
    from backend.concepts.concept_registry import ConceptRegistry
    from backend.evidence import _pattern
    from backend.tutor.diagnostic import OPTIONS
    from backend.tutor.misconception_registry import COMMON_MISCONCEPTIONS

    patterns = {c.name: _pattern(c) for c in ConceptRegistry().all()}
    out: dict[str, float] = {"questions": 0, "wrong_options": 0, "foreign": 0, "foreign_floor": 0, "names_other_concept": 0, "topical": 0, "foreign_topical": 0}
    for concept, items in ASKABLE.items():
        if concept.startswith("Math: "):
            continue
        own = {" ".join(t.lower().split()) for t in COMMON_MISCONCEPTIONS.get(concept, [])}
        for number, item in enumerate(items, start=1):
            topic = _topic_terms(f"{concept} {item['question']} {item['answer']}")
            wrong = [o for o in options_for(question_id(concept, number)) if o != item["answer"]]
            out["questions"] += 1
            out["wrong_options"] += len(wrong)
            out["foreign_floor"] += max(0, (OPTIONS - 1) - len(own))
            for option in wrong:
                foreign = " ".join(option.lower().split()) not in own
                topical = bool(topic & _topic_terms(option))
                out["foreign"] += foreign
                out["topical"] += topical
                out["foreign_topical"] += foreign and topical
                out["names_other_concept"] += any(name != concept and pattern.search(option) and not pattern.search(f"{item['question']} {item['answer']}") for name, pattern in patterns.items())
    out["topical_share"] = out["topical"] / out["wrong_options"] if out["wrong_options"] else 1.0
    return out
