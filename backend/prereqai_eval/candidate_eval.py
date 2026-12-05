"""Precision of the candidate terms PreReqAI proposes, at 20, on the six real papers, against AI-written PROVISIONAL labels (candidate_labels.json: `papers` for the first filter's candidates, `papers_returned` for the others).

A returned candidate counts as genuine only when it is labelled `term`; one with no label counts as NOT genuine and is reported as unlabelled, so a missing label can only lower the score. The rules were developed on the development papers (DPO, Mixtral,
Chain-of-Thought) and the held-out papers (GQA, Mistral 7B, Constitutional AI) are reported apart. Recall is the share of the labelled genuine terms the wording filter still accepts (`candidate_terms.accepts`)."""
from typing import Any
import json
from pathlib import Path

LABELS = Path(__file__).resolve().parent / "candidate_labels.json"
DEVELOPMENT = ("dpo", "mixtral", "chain-of-thought")
HELD_OUT = ("gqa", "mistral-7b", "constitutional-ai")


def labels(path=LABELS):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    merged: dict[str, Any] = {}
    for section in ("papers", "papers_returned"):
        for paper, terms in data.get(section, {}).items():
            merged.setdefault(paper, {}).update({term.lower(): label for term, label in terms.items()})
    return merged


def precision_at_20(papers, finder, path=LABELS):
    """{paper id: {returned, genuine, noise, known, unlabelled, precision}} for `finder(paper)` -> [{term, ...}], at most 20 candidates each."""
    known, rows = labels(path), {}
    for paper_id, paper in papers.items():
        terms = [candidate["term"].lower() for candidate in finder(paper)][:20]
        marks = [known.get(paper_id, {}).get(term, "unlabelled") for term in terms]
        rows[paper_id] = {"returned": len(terms), "genuine": marks.count("term"), "noise": marks.count("noise"), "known": marks.count("known"), "unlabelled": marks.count("unlabelled"),
                          "precision": round(marks.count("term") / len(terms), 3) if terms else 0.0}
    return rows


def pooled(rows, ids):
    chosen = [rows[i] for i in ids if i in rows]
    returned, genuine = sum(r["returned"] for r in chosen), sum(r["genuine"] for r in chosen)
    return {"papers": len(chosen), "returned": returned, "genuine": genuine, "unlabelled": sum(r["unlabelled"] for r in chosen), "precision": round(genuine / returned, 3) if returned else 0.0}


def genuine_recall(accepts, path=LABELS):
    """(accepted, total, share) of the baseline labels marked `term` that `accepts(term)` still lets through."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    terms = [term for section in data["papers"].values() for term, label in section.items() if label == "term"]
    accepted = sum(bool(accepts(term)) for term in terms)
    return accepted, len(terms), round(accepted / len(terms), 3) if terms else 1.0


def pair_evaluation(same=None, path=LABELS):
    """Same/distinct pair evaluation of candidate normalisation. `same(a, b)` says whether two phrases are one term (default: `candidate_terms._norm` equality). Reports false merges (a distinct pair judged the same: must be zero)
    and missed variants (a same pair judged distinct), with the pairs themselves."""
    from backend.concepts.candidate_terms import _norm

    judge = same or (lambda a, b: _norm(a) == _norm(b))
    pairs = json.loads(Path(path).read_text(encoding="utf-8")).get("pairs", {})
    merges = [tuple(p) for p in pairs.get("distinct", []) if judge(*p)]
    missed = [tuple(p) for p in pairs.get("same", []) if not judge(*p)]
    return {"same_pairs": len(pairs.get("same", [])), "distinct_pairs": len(pairs.get("distinct", [])), "false_merges": merges, "missed_variants": missed}
