"""How much a gate score can be trusted: its sample size, a seeded bootstrap interval, the provenance of its labels and whether it is too close to its floor to mean anything.

Every number the gate prints is a point estimate over a small set of items, most of them labelled by an AI assistant and not reviewed by a person, and some produced by simulation. A floor that sits inside the interval of
the score that set it can neither show a regression nor an improvement, and a score on 6 items says little whatever its value. For a rate (a share of items) with its count, `interval` returns a percentile bootstrap
interval (resampling the item outcomes with a seeded generator, so a report is reproducible) and the Wilson interval, which stays honest at 0 and 1 where the bootstrap collapses to a point; the wider of the two is used to judge. A
score is flagged `low_power` when its item count is unknown or under MIN_ITEMS, and `floor_within_noise` when its floor lies inside the interval. Scores that are not rates over countable items (MRR, size floors) get no interval and say
why. Nothing here validates a score on real learners or unseen papers: `provenance` names where each label set comes from and `validated_on_real_learners` is false for every group."""
import hashlib
import random
from math import sqrt

MIN_ITEMS = 30
MIN_CLUSTERS = 5  # fewer papers than this cannot say how much the questions of one paper resemble each other
Z95 = 1.959964
SEED, RESAMPLES, LEVEL = 2026, 2000, 0.95

PROVENANCE = {
    "text_fixtures": "synthetic text fixtures written for this repository; the rules were developed against them",
    "synthetic_pdf": "synthetic PDFs generated for this repository; truth known by construction",
    "synthetic_evidence": "synthetic PDFs generated for this repository; truth known by construction",
    "real_papers_provisional": "annotations written and approved by an AI assistant, not reviewed by a person; the rules were tuned alongside them",
    "heldout_invariants": "structural invariants of three held-out papers; no labels",
    "retrieval_real": "questions written by an AI assistant, not reviewed by a person",
    "answer_grounding": "questions written by an AI assistant, not reviewed by a person",
    "claim_grounding": "claims written by an AI assistant, not reviewed by a person",
    "math_subtopics": "equations and labels written by an AI assistant, not extracted from real PDFs; the rules were tuned on them",
    "math_real": "annotations written by an AI assistant from real PDFs, not reviewed by a person",
    "prerequisites_real": "annotations written by an AI assistant, not reviewed by a person (provisional)",
    "negative_controls": "documents written for this repository",
    "prerequisite_graph": "structural validation of a curated table; no labels",
    "mastery_misspecification": "SYNTHETIC stress test: simulated learners whose true guess and slip differ from the model's assumptions; not validation on real learners",
    "mastery_simulation": "simulated learners whose answer probabilities are assumptions, not data about real learners",
}
VALIDITY = ("No score here is validated on real learners or on papers the rules were not developed against: the floors guard against regressions. An interval covers the sampling noise of the items used (items of one paper are treated as correlated where the paper is known), "
            "not the quality of their labels.")


def _seed(group, metric):
    return int.from_bytes(hashlib.sha256(f"{SEED}|{group}|{metric}".encode()).digest()[:8], "big")


def bootstrap_interval(successes, n, seed=SEED, resamples=RESAMPLES, level=LEVEL):
    """(low, high) percentile bootstrap interval of the share `successes` / `n`, resampling n item outcomes `resamples` times with a generator seeded by `seed`; None for no items."""
    if n <= 0:
        return None
    outcomes = [1] * round(successes) + [0] * (n - round(successes))
    rng = random.Random(seed)
    shares = sorted(sum(rng.choices(outcomes, k=n)) / n for _ in range(resamples))
    tail = (1 - level) / 2
    return shares[int(tail * (resamples - 1))], shares[int((1 - tail) * (resamples - 1) + 0.9999)]


def wilson_interval(successes, n, z=Z95):
    """The Wilson score interval of a share (well behaved at 0, 1 and small n); None for no items."""
    if n <= 0:
        return None
    p, z2 = successes / n, z * z
    centre, margin = p + z2 / (2 * n), z * sqrt(p * (1 - p) / n + z2 / (4 * n * n))
    return max(0.0, (centre - margin) / (1 + z2 / n)), min(1.0, (centre + margin) / (1 + z2 / n))


def cluster_stats(clusters):
    """{"clusters", "n", "rho", "design_effect", "effective_n"} for per-paper (successes, items) pairs: the intra-paper correlation rho by the one-way analysis-of-variance estimator (floored at 0), the design effect
    1 + (mean size - 1) * rho and the effective sample size n / design effect. Questions of one paper are not independent draws, so n items are worth fewer than n. None for fewer than two non-empty papers: with a single paper
    the correlation cannot be estimated at all."""
    clusters = [(float(a), int(b)) for a, b in clusters if b and b > 0]
    k, n = len(clusters), sum(b for _, b in clusters)
    if k < 2 or n <= k:
        return None
    grand = sum(a for a, _ in clusters) / n
    between = sum(b * (a / b - grand) ** 2 for a, b in clusters) / (k - 1)
    within = sum(b * (a / b) * (1 - a / b) for a, b in clusters) / (n - k)
    size = (n - sum(b * b for _, b in clusters) / n) / (k - 1)  # the ANOVA "average" cluster size
    rho = max(0.0, (between - within) / (between + (size - 1) * within)) if between + (size - 1) * within > 0 else 0.0
    mean_size = n / k
    deff = max(1.0, 1 + (mean_size - 1) * rho)
    return {"clusters": k, "n": n, "rho": round(rho, 3), "design_effect": round(deff, 3), "effective_n": round(n / deff, 1)}


def cluster_bootstrap_interval(clusters, seed=SEED, resamples=RESAMPLES, level=LEVEL):
    """(low, high) percentile interval of the pooled share when whole papers are resampled with replacement (a paper's questions stay together); None for fewer than two non-empty papers."""
    clusters = [(float(a), int(b)) for a, b in clusters if b and b > 0]
    if len(clusters) < 2:
        return None
    rng, shares = random.Random(seed), []
    for _ in range(resamples):
        drawn = rng.choices(clusters, k=len(clusters))
        shares.append(sum(a for a, _ in drawn) / sum(b for _, b in drawn))
    shares.sort()
    tail = (1 - level) / 2
    return shares[int(tail * (resamples - 1))], shares[int((1 - tail) * (resamples - 1) + 0.9999)]


def interval(value, n, group="", metric="", seed=None):
    """{"n", "bootstrap": [low, high], "wilson": [low, high], "low": the lower of the two, "high": the higher} for a share `value` over `n` items, or {"n": n} with no interval when n is unknown or zero."""
    if not n or n <= 0:
        return {"n": n if n else None}
    boot, wilson = bootstrap_interval(value * n, int(n), _seed(group, metric) if seed is None else seed), wilson_interval(value * n, int(n))
    return {"n": int(n), "bootstrap": [round(boot[0], 3), round(boot[1], 3)], "wilson": [round(wilson[0], 3), round(wilson[1], 3)],
            "low": round(min(boot[0], wilson[0]), 3), "high": round(max(boot[1], wilson[1]), 3)}


def annotate(checks, sizes, notes=None, clusters=None):
    """Adds `uncertainty` and `provenance` to every check (in place) and returns the metrics that need care. `sizes` maps (group, metric) to the number of items a rate rests on; `notes` maps (group, metric) to why a metric has no
    interval (MRR is a mean of per-question values the report does not keep)."""
    notes, clusters = notes or {}, clusters or {}
    flagged = []
    for check in checks:
        group, metric, value, floor = check["group"], check["metric"], check["value"], check["threshold"]
        entry = {"provenance": PROVENANCE.get(group, "unrecorded"), "validated_on_real_learners": False}
        if value > 1.0 or floor > 1.0 or floor < 0.0:  # a count or a size floor, not a share
            entry.update(kind="count", n=None, note="a size floor, not a rate")
        elif (group, metric) in notes:
            entry.update(kind="not_a_rate", n=sizes.get((group, metric), check.get("n")), note=notes[(group, metric)])
        else:
            n = sizes.get((group, metric), check.get("n"))
            spread = interval(value, n, group, metric)
            entry.update(kind="rate", **spread)
            reasons = []
            if (group, metric) in clusters:
                per_paper = clusters[(group, metric)]
                stats, boot = cluster_stats(per_paper), cluster_bootstrap_interval(per_paper, _seed(group, metric + "|clusters"))
                if stats and boot:
                    entry.update(clusters=stats["clusters"], rho=stats["rho"], design_effect=stats["design_effect"], effective_n=stats["effective_n"], cluster_bootstrap=[round(boot[0], 3), round(boot[1], 3)])
                    spread["low"], spread["high"] = round(min(spread["low"], boot[0]), 3), round(max(spread["high"], boot[1]), 3)
                    entry["low"], entry["high"] = spread["low"], spread["high"]
                    if stats["effective_n"] < MIN_ITEMS:
                        reasons.append(f"{stats['n']} items from {stats['clusters']} papers are worth {stats['effective_n']} independent ones (design effect {stats['design_effect']}; under {MIN_ITEMS})")
                    if stats["clusters"] < MIN_CLUSTERS:
                        reasons.append(f"only {stats['clusters']} papers (under {MIN_CLUSTERS}): the paper-level interval is itself uncertain")
                else:
                    entry.update(clusters=len([1 for _, b in per_paper if b]), effective_n=None)
                    reasons.append("one paper only: the correlation between its items cannot be estimated, so the interval counts them as independent")
            if not n and check.get("n_note"):
                entry["n_note"] = check["n_note"]
            elif not n:
                reasons.append("the number of items is not recorded")
            elif n < MIN_ITEMS:
                reasons.append(f"only {n} items (under {MIN_ITEMS})")
            if "low" in spread and spread["low"] < floor <= value + 1e-9 and floor > 0:
                entry["floor_within_noise"] = True
                reasons.append(f"the floor {floor} lies inside the {int(LEVEL * 100)}% interval [{spread['low']}, {spread['high']}], so a score at it shows neither a regression nor an improvement")
            if reasons:
                entry["low_power"] = True
                entry["low_power_reasons"] = reasons
                flagged.append((group, metric))
        check["uncertainty"] = entry
    return flagged


def render(checks):
    """Lines for the report: the sample size and interval of each rate, and the metrics that are low-power."""
    lines, flagged = [], [c for c in checks if c.get("uncertainty", {}).get("low_power")]
    rated = [c for c in checks if c.get("uncertainty", {}).get("low") is not None]
    for check in rated:
        u = check["uncertainty"]
        extra = f" papers={u['clusters']} n_eff={u['effective_n']}" if u.get("clusters") else ""
        lines.append(f"  {check['group']:<24}{check['metric']:<34}n={u['n']:<5}95% interval [{u['low']:.3f}, {u['high']:.3f}]{extra}" + ("  LOW-POWER" if u.get("low_power") else ""))
    if flagged:
        lines.append(f"low-power scores ({len(flagged)}): too few items, an unrecorded item count, or a floor inside the noise; read them as descriptive:")
        for check in flagged:
            lines.append(f"  {check['group']}/{check['metric']}: " + "; ".join(check["uncertainty"]["low_power_reasons"]))
    groups = sorted({c["group"] for c in checks})
    lines.append("label provenance: " + "; ".join(f"{g}: {PROVENANCE.get(g, 'unrecorded')}" for g in groups))
    lines.append(VALIDITY)
    return lines


def mcnemar_exact(lost, gained):
    """Exact McNemar test for paired binary outcomes: `lost` items that passed at the baseline and fail now, `gained` the reverse; items that did not change carry no information. Under no change each discordant
    pair is equally likely to go either way, so `lost` ~ Binomial(lost + gained, 1/2). Returns the discordant count, the one-sided p of a regression at least this large (the gate's direction) and the two-sided p.
    With few discordant pairs these p-values stay large even for a real change (3 lost, 0 gained: one-sided 0.125): they are reported, never turned into a claim of significance."""
    from math import comb

    n = lost + gained
    if n == 0:
        return {"discordant": 0, "p_one_sided": 1.0, "p_two_sided": 1.0}
    tail = lambda k: sum(comb(n, i) for i in range(k, n + 1)) / 2 ** n
    low = lambda k: sum(comb(n, i) for i in range(0, k + 1)) / 2 ** n
    one = tail(lost)
    two = min(1.0, 2 * min(tail(lost), low(lost)))
    return {"discordant": n, "p_one_sided": round(one, 4), "p_two_sided": round(two, 4)}
