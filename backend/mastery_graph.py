"""Evidence along the prerequisite graph, bounded, deterministic and labelled as inferred.

Mastery (backend/mastery_model.py) is estimated for each concept from its own graded answers. A learner who has mastered a concept that builds on another has, in all likelihood, the other; and one who clearly lacks a prerequisite cannot be
trusted to have mastered what needs it. This module turns both into explicit, explained statements and never into a changed measurement:
* SUPPORT: a concept D with strong DIRECT evidence (estimate p of at least SUPPORT_P from at least SUPPORT_ANSWERS graded answers) says its prerequisites X are probably known. X gets an INFERRED estimate PRIOR + SUPPORT_SHARE * (p(D) - PRIOR),
  never above INFER_CAP (below the mastery threshold: an inferred estimate never says "mastered"). It is only given to a concept with no direct estimate, or an unsettled one that is not clearly failing; a concept with its own graded
  answers keeps its own estimate, which always takes precedence.
* CAP: a prerequisite X that the learner clearly lacks (direct estimate not mastered, at least FAIL_ANSWERS answers, p at most FAIL_P) caps the DISPLAYED estimate of each concept D that needs X at CAP_P and denies it "mastered" until X is shown;
  D's direct estimate is kept as `p_direct`.
Only DIRECT estimates are sources, so evidence never chains (no hop of a hop, no cycle can feed itself), a concept is influenced by at most the strongest source, and every result lists the evidence it rests on. The parameters are explicit
choices, not fitted to learners."""
from typing import Any
from backend import mastery_model

SUPPORT_P, SUPPORT_ANSWERS, SUPPORT_SHARE, INFER_CAP = 0.85, 3, 0.5, 0.60
FAIL_ANSWERS, FAIL_P, CAP_P = 2, 0.35, 0.70


def _strong(estimate):
    return estimate is not None and (estimate["mastered"] or (estimate["p"] >= SUPPORT_P and estimate["answers"] >= SUPPORT_ANSWERS))


def _failing(estimate):
    return estimate is not None and not estimate["mastered"] and estimate["answers"] >= FAIL_ANSWERS and estimate["p"] <= FAIL_P


def infer(estimates, needs):
    """{concept: {"p", "p_direct", "mastered", "source", "evidence"}} for every concept in `estimates` ({concept: mastery estimate or None}); `needs` is {concept: [concepts it builds on]} (a concept's own name is ignored).
    source is "direct" (its own estimate, unchanged), "inferred" (no usable direct estimate: p comes from a dependent) or "capped" (direct, shown no higher than CAP_P and not mastered, because of a prerequisite it lacks)."""
    support: dict[str, Any] = {}
    caps: dict[str, Any] = {}
    for name, estimate in estimates.items():
        for need in needs.get(name, []):
            if need == name or need not in estimates:
                continue
            if _strong(estimate):
                value = min(INFER_CAP, mastery_model.PRIOR + SUPPORT_SHARE * (estimate["p"] - mastery_model.PRIOR))
                if need not in support or value > support[need][0]:
                    support[need] = (value, name, estimate["p"])
            if _failing(estimates[need]):
                caps.setdefault(name, []).append(need)
    out = {}
    for name, estimate in estimates.items():
        if estimate is not None:
            row = {"p": estimate["p"], "p_direct": estimate["p"], "mastered": bool(estimate["mastered"]), "source": "direct", "evidence": [{"kind": "direct", "answers": estimate["answers"]}]}
            blockers = sorted(caps.get(name, []))
            if blockers and (estimate["p"] > CAP_P or estimate["mastered"]):
                row.update(p=min(estimate["p"], CAP_P), mastered=False, source="capped", evidence=[*row["evidence"], *({"kind": "capped_by_prerequisite", "prerequisite": need} for need in blockers)])
            elif blockers:
                row["evidence"] = [*row["evidence"], *({"kind": "prerequisite_lacking", "prerequisite": need} for need in blockers)]
            if name in support and not _failing(estimate) and estimate["p"] < support[name][0]:
                row["inferred_support"] = {"p": round(support[name][0], 3), "from": support[name][1]}  # shown beside the direct estimate, never in place of it
            out[name] = row
        elif name in support:
            value, dependent, dependent_p = support[name]
            out[name] = {"p": round(value, 3), "p_direct": None, "mastered": False, "source": "inferred",
                         "evidence": [{"kind": "inferred_from_dependent", "dependent": dependent, "dependent_p": dependent_p, "effect": round(value - mastery_model.PRIOR, 3)}]}
        else:
            out[name] = {"p": None, "p_direct": None, "mastered": False, "source": "none", "evidence": []}
    return out


def implied_known(estimates, needs):
    """{concept: the dependent that implies it} for concepts that need not be probed: a strong direct dependent builds on them, and they are not themselves clearly failing. They are LIKELY known (never mastered)."""
    return {name: row["evidence"][0]["dependent"] if row["source"] == "inferred" else row["inferred_support"]["from"] for name, row in infer(estimates, needs).items()
            if (row["source"] == "inferred" or ("inferred_support" in row and row["source"] == "direct" and not row["mastered"])) and not _failing(estimates[name])}
