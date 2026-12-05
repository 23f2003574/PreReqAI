"""The evaluation recomputed on HUMAN-REVIEWED labels only (review.consensus: at least two independent humans agreeing), reported beside, never mixed into, the provisional scores of the AI-written labels.

Applicable scorers: the prerequisite recommendations (recall on reviewed `needed` items, false-positive rate on reviewed `not_needed` ones), retrieval (recall@5 on reviewed `valid` questions) and the candidate terms (precision of the returned candidates that have a reviewed label). The claim-grounding and equation label sets have no scorer that takes per-item labels, so they are listed as
unscored. Each metric carries its sample size and a Wilson interval and names the reviewers (name, kind, date). `real` is true only for the repository's own review store (reviews/); a report computed from any other folder (a test's synthetic reviewers) says it is NOT the repository's record, and nothing here turns synthetic reviewers
into validation. With no reviewed item every metric says "no reviewed items" and the provisional scores are unchanged."""
from typing import Any
from . import review
from .uncertainty import wilson_interval

APPLICABLE = ("prerequisites", "retrieval", "candidates")
UNSCORED = ("claims", "equations")


def _share(successes, total):
    interval = wilson_interval(successes, total)
    return {"value": round(successes / total, 3) if total else None, "successes": successes, "n": total, "interval": [round(x, 3) for x in interval] if interval else None}


def _reviewers(items):
    return sorted({f"{name} ({kind}, {when})" for item in items.values() for name, kind, when in item["reviewers"]})


def prerequisites(papers, folder=None):
    reviewed = review.consensus("prerequisites", folder)
    if not reviewed:
        return {"reviewed_items": 0, "note": "no reviewed items"}
    positives = negatives = hit = false_positive = 0
    for item_id, item in reviewed.items():
        paper_id, concept = item_id.split("|", 1)
        if paper_id not in papers:
            continue
        predicted = {p.concept for p in papers[paper_id].prerequisites}
        if item["label"] == "needed":
            positives += 1
            hit += concept in predicted
        else:
            negatives += 1
            false_positive += concept in predicted
    return {"reviewed_items": len(reviewed), "recall_on_needed": _share(hit, positives), "false_positive_rate_on_not_needed": _share(false_positive, negatives), "reviewers": _reviewers(reviewed)}


def retrieval(papers, folder=None):
    from . import retrieval_real

    reviewed = review.consensus("retrieval", folder)
    if not reviewed:
        return {"reviewed_items": 0, "note": "no reviewed items"}
    questions = [q for path in (retrieval_real.QUESTIONS, retrieval_real.BLINDED_QUESTIONS, retrieval_real.COT_HOLDOUT) for q in retrieval_real.load(path)["questions"] if reviewed.get(q["id"], {}).get("label") == "valid"]
    if not questions:
        return {"reviewed_items": len(reviewed), "note": "no reviewed valid questions", "reviewers": _reviewers(reviewed)}
    report = retrieval_real.evaluate(papers, {"questions": questions, "status": "human_reviewed", "provenance": "questions two or more humans judged valid"})
    hybrid = report["systems"]["hybrid"]
    return {"reviewed_items": len(reviewed), "recall_at_k": _share(round(hybrid["recall_at_k"] * report["questions"]), report["questions"]), "k": report["k"], "reviewers": _reviewers(reviewed)}


def candidates(papers, finder, folder=None):
    reviewed = review.consensus("candidates", folder)
    if not reviewed:
        return {"reviewed_items": 0, "note": "no reviewed items"}
    labelled = genuine = 0
    for paper_id, paper in papers.items():
        for candidate in finder(paper)[:20]:
            item = reviewed.get(f"{paper_id}|{candidate['term']}") or reviewed.get(f"{paper_id}|{candidate['term'].lower()}")
            if item:
                labelled += 1
                genuine += item["label"] == "term"
    return {"reviewed_items": len(reviewed), "precision_of_reviewed_candidates": _share(genuine, labelled), "reviewers": _reviewers(reviewed)}


def report(folder=None):
    """{"real", "reviewed_total", metrics: {...}, "unscored": [...]} for the review store `folder` (None: the repository's own). The real papers are analysed only when something is reviewed."""
    counts = {name: len(review.consensus(name, folder)) for name in review.LABEL_SETS}
    out: dict[str, Any] = {"real": folder is None, "source": "the repository's review records" if folder is None else "a custom folder: NOT the repository's record of human review", "reviewed_total": sum(counts.values()), "reviewed_by_set": counts,
           "unscored": [name for name in UNSCORED if counts.get(name)], "metrics": {}}
    if not out["reviewed_total"]:
        out["metrics"] = {name: {"reviewed_items": 0, "note": "no reviewed items"} for name in APPLICABLE}
        return out
    from . import gate
    from .candidate_eval import HELD_OUT, DEVELOPMENT
    from backend.concepts import candidate_terms

    papers = gate._real_papers(set(DEVELOPMENT + HELD_OUT))  # the six real papers every label set refers to
    out["metrics"] = {"prerequisites": prerequisites(papers, folder), "retrieval": retrieval(papers, folder), "candidates": candidates(papers, candidate_terms.find, folder)}
    return out


def render(result):
    if not result["reviewed_total"]:
        return ["human-reviewed metrics: none (0 reviewed items); every score above is provisional, computed on AI-written labels"]
    lines = [f"human-reviewed metrics ({result['source']}; {result['reviewed_total']} reviewed items):"]
    for name, metric in result["metrics"].items():
        if metric.get("reviewed_items") == 0:
            lines.append(f"  {name}: no reviewed items")
            continue
        parts = [f"{key} {value['value']} (n={value['n']}, 95% interval {value['interval']})" for key, value in metric.items() if isinstance(value, dict) and "n" in value]
        lines.append(f"  {name}: " + ("; ".join(parts) or metric.get("note", "")) + (f"; reviewers: {', '.join(metric['reviewers'])}" if metric.get("reviewers") else ""))
    if result["unscored"]:
        lines.append("  unscored (no per-item scorer): " + ", ".join(result["unscored"]))
    return lines
