"""Blinded, stratified review packets: a defensible sample of the AI-written labels that two independent people can review.

`build` draws, for each label set, a deterministic stratified sample (strata = the paper or concept an item belongs to, proportional allocation with at least one item per stratum while the size allows) of the items no two
people have settled yet. Both reviewers get the SAME items (a shared sample is what makes Cohen's kappa computable) in blind sheets: the AI label is never in them. `report` states the sample size, the population, the strata
covered and the worst-case 95% margin of error (finite-population corrected) of estimating how often the AI label is right; `progress` counts, per label set and only from the review store, how many sampled items have no human
decision, one, or two; `import_sheet` refuses a sheet that is not blind, names an item outside the packet or covers another label set, and otherwise records the decisions through review.import_sheet (which needs an
issued reviewer key, so an item is never human-reviewed without a valid record). Building a packet creates no review: before anyone reviews, progress and `--review-status` both report zero."""
import hashlib
import json
import math

from . import review

FORMAT = "prereqai-review-packet"
Z95 = 1.96


def _frame(label_set, folder):
    store = review.load_store(label_set, folder)["items"]
    return [i for i in review.items(label_set) if review._status(store.get(i["id"]) or {"reviews": []})[0] != "human_reviewed"]


def sample(label_set, size, seed, folder=None):
    """{ids, strata: {name: {population, sample}}, population, frame_sha256} for a stratified sample of at most `size` unsettled items. ReviewError for a size below 1."""
    if isinstance(size, bool) or not isinstance(size, int) or size < 1:
        raise review.ReviewError("the sample size must be a whole number of at least 1")
    frame = _frame(label_set, folder)
    by_stratum: dict[str, list] = {}
    for item in frame:
        by_stratum.setdefault(review._unit(item), []).append(item["id"])
    size = min(size, len(frame))
    names = sorted(by_stratum)
    quota = {name: 0 for name in names}
    if size >= len(names):
        quota = {name: 1 for name in names}
    order = sorted(names, key=lambda n: hashlib.sha256(f"{seed}:{label_set}:{n}".encode()).hexdigest())
    spare = size - sum(quota.values())
    weights = {n: len(by_stratum[n]) for n in names}
    total = sum(weights.values()) or 1
    for name in names:  # proportional share of the remaining places, capped by the stratum's size
        extra = min(len(by_stratum[name]) - quota[name], int(spare * weights[name] / total))
        quota[name] += max(extra, 0)
    left = size - sum(quota.values())
    while left > 0:  # what rounding left over goes one place at a time to the strata in a seeded order, never beyond a stratum's size
        placed = False
        for name in order:
            if left > 0 and quota[name] < len(by_stratum[name]):
                quota[name] += 1
                left -= 1
                placed = True
        if not placed:
            break
    ids, strata = [], {}
    for name in names:
        ranked = sorted(by_stratum[name], key=lambda i: hashlib.sha256(f"{seed}:{label_set}:{i}".encode()).hexdigest())
        chosen = ranked[:quota[name]]
        ids.extend(chosen)
        strata[name] = {"population": len(by_stratum[name]), "sample": len(chosen)}
    frame_hash = hashlib.sha256(json.dumps(sorted(i["id"] for i in frame)).encode()).hexdigest()
    return {"ids": sorted(ids), "strata": strata, "population": len(frame), "frame_sha256": frame_hash}


def build(size_per_set, seed, label_sets=None, folder=None):
    """The packet: {format, seed, sets: {label_set: sample}}. `size_per_set` is a whole number or {label_set: size}."""
    chosen = list(label_sets or review.LABEL_SETS)
    sets = {name: sample(name, size_per_set[name] if isinstance(size_per_set, dict) else size_per_set, seed, folder) for name in sorted(chosen) if not isinstance(size_per_set, dict) or name in size_per_set}
    return {"format": FORMAT, "seed": str(seed), "blind": True, "note": "Both reviewers review the same items. The AI labels are not in the sheets. Building this packet created no review.", "sets": sets}


def sheets(packet, folder=None):
    """{label_set: blind sheet restricted to the packet's items}; the AI label is absent from every row."""
    out = {}
    for name, found in packet["sets"].items():
        sheet = review.export_sheet(name, reveal_ai=False, folder=folder)
        keep = set(found["ids"])
        sheet["items"] = [row for row in sheet["items"] if row["id"] in keep]
        sheet["packet_seed"] = packet["seed"]
        out[name] = sheet
    return out


def report(packet):
    """[{label_set, population, sample, strata, strata_covered, margin_of_error_95}] : the margin is the worst case (a true agreement of 0.5) half-width of a 95% interval of the AI-label accuracy estimated from the sample, finite-population corrected."""
    rows = []
    for name, found in packet["sets"].items():
        n, big = len(found["ids"]), found["population"]
        margin = Z95 * math.sqrt(0.25 / n * ((big - n) / (big - 1) if big > 1 else 0)) if n else None
        covered = sum(1 for s in found["strata"].values() if s["sample"])
        rows.append({"label_set": name, "population": big, "sample": n, "strata": len(found["strata"]), "strata_covered": covered, "margin_of_error_95": round(margin, 3) if margin is not None else None})
    return rows


def progress(packet, folder=None):
    """{label_set: {sample, no_human, one_human, two_or_more, human_reviewed, disputed, kappa}} counted ONLY from the review store, for the packet's items."""
    out = {}
    for name, found in packet["sets"].items():
        store = review.load_store(name, folder)["items"]
        counts = {"sample": len(found["ids"]), "no_human": 0, "one_human": 0, "two_or_more": 0, "human_reviewed": 0, "disputed": 0}
        by_reviewer: dict[str, dict] = {}
        for item_id in found["ids"]:
            entry = store.get(item_id) or {"reviews": []}
            humans = {r["key_id"]: r["label"] for r in entry["reviews"] if r["kind"] == "human" and r.get("key_id")}
            counts["no_human" if not humans else "one_human" if len(humans) == 1 else "two_or_more"] += 1
            status = review._status(entry)[0] if entry["reviews"] else "ai_written_unreviewed"
            counts["human_reviewed"] += status == "human_reviewed"
            counts["disputed"] += status == "disputed"
            for key, label in humans.items():
                by_reviewer.setdefault(key, {})[item_id] = label
        names = sorted(by_reviewer)
        kappas = []
        for a in range(len(names)):
            for b in range(a + 1, len(names)):
                shared = sorted(set(by_reviewer[names[a]]) & set(by_reviewer[names[b]]))
                kappas.append({"items": len(shared), "kappa": review.cohen_kappa([by_reviewer[names[a]][s] for s in shared], [by_reviewer[names[b]][s] for s in shared])})
        out[name] = {**counts, "kappa": kappas}
    return out


def import_sheet(sheet, packet, folder=None, raw=b""):
    """Validate a filled-in sheet against the packet, then record it with review.import_sheet. ReviewError, recording nothing, for a sheet that is not blind, carries an AI label, names another label set or an item the packet did not sample."""
    if not isinstance(packet, dict) or packet.get("format") != FORMAT:
        raise review.ReviewError("this is not a review packet")
    if not isinstance(sheet, dict) or sheet.get("label_set") not in packet["sets"]:
        raise review.ReviewError("the sheet is for a label set that is not in the packet")
    if sheet.get("blind") is not True or any("ai_label" in row for row in sheet.get("items", [])):
        raise review.ReviewError("the sheet is not blind (it shows the AI's label): a decision made after seeing it cannot count")
    allowed = set(packet["sets"][sheet["label_set"]]["ids"])
    stray = sorted({row.get("id") for row in sheet.get("items", [])} - allowed)
    if stray:
        raise review.ReviewError(f"the sheet has items the packet did not sample: {stray[:3]}")
    return review.import_sheet(sheet, folder=folder, raw=raw)
