"""Human review of the AI-written evaluation labels, with its provenance.

Six label sets were written (the practice bank's answer keys among them) by an AI assistant and no person has checked them: the prerequisite annotations, the retrieval questions (both files), the claim-grounding cases, the candidate-term labels and the real-equation labels.
This module is the mechanism for that check, not the check: `export_sheet` writes a review sheet (each item with its evidence and the allowed answers; the AI's own label is HIDDEN unless asked for, so a reviewer is blind to it),
`import_sheet` records a reviewer's decisions with who, what kind of reviewer and when, and `summarize` says where every item stands:
* ai_written_unreviewed: no human decided it; * human_single: one human decided it (not enough); * human_reviewed: at least MIN_HUMANS independent humans (distinct names) gave the same label, which becomes the consensus label;
* disputed: humans disagree (reported with each reviewer's label). An AI reviewer's decision is recorded (kind "ai") and counted nowhere: it can never promote an item. The original AI label is never changed; the consensus is stored beside it.
Cohen's kappa is reported for every pair of human reviewers over the items both decided. Reviews live in reviews/<label set>.json (append-only per reviewer: a later import by the same reviewer replaces their label and keeps the
earlier one in `history`). Reviewer tests in this repository use synthetic reviewers and prove only that the mechanism works; today no item has a human review, and every report says so."""
from typing import Any
import hashlib
import json
import secrets
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
REVIEWS = HERE / "reviews"
MIN_HUMANS = 2
SHEET, STORE = "prereqai-review-sheet", "prereqai-label-reviews"
KINDS = ("human", "ai", "synthetic")  # only "human" can count towards consensus; "ai" and "synthetic" reviewers are always labelled as such
KEYS, KEY_FORMAT = "reviewer_keys.json", "prereqai-reviewer-keys"


def _load(name):
    return json.loads((HERE / name).read_text(encoding="utf-8"))


_SENTENCES: dict = {}


def _paper_sentences(paper_id):
    """[(page, sentence)] of a shipped paper's text (empty when its PDF or PyMuPDF is not available); read once."""
    if paper_id not in _SENTENCES:
        found = []
        try:
            import re

            import pymupdf

            from . import retrieval_real

            path = retrieval_real.pdf_paths([paper_id]).get(paper_id)
            if path:
                with pymupdf.open(path) as document:
                    for number, page in enumerate(document, start=1):
                        text = " ".join(page.get_text().split())
                        found += [(number, sentence) for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z])", text) if 30 <= len(sentence) <= 500]
        except Exception:  # no source text: the item is then shown without passages, and says so
            found = []
        _SENTENCES[paper_id] = found
    return _SENTENCES[paper_id]


def evidence(paper_id, phrases, limit=3):
    """[{page, sentence}] up to `limit` sentences of the paper that contain any of `phrases` (case-insensitive, whole words): the passages a reviewer needs to judge the item. [] when the paper's text is not available."""
    import re

    patterns = [re.compile(r"\b" + re.escape(str(p).lower()) + r"s?\b") for p in phrases if p and len(str(p)) >= 3]
    hits = [{"page": page, "sentence": sentence} for page, sentence in _paper_sentences(paper_id) if any(pattern.search(sentence.lower()) for pattern in patterns)]
    step = max(1, len(hits) // limit)
    return hits[::step][:limit]


NEGATIVES_PER_PAPER = 3


def _prerequisites():
    from backend.concepts.concept_registry import ConceptRegistry

    registry = sorted(concept.name for concept in ConceptRegistry().all())
    for paper, concepts in _load("prerequisite_annotations.json")["papers"].items():
        for concept in concepts:
            yield {"id": f"{paper}|{concept}", "context": {"paper": paper, "concept": concept, "question": f"Must a reader already know '{concept}' to follow the paper '{paper}'?", "passages": evidence(paper, [concept])},
                   "choices": ["needed", "not_needed"], "ai_label": "needed"}
        # negative controls: registry concepts nobody annotated for this paper, picked by a fixed hash so the sample never changes; the AI label (not_needed) is the absence of an annotation, provisional like the rest
        others = sorted((c for c in registry if c not in concepts), key=lambda c: hashlib.sha256(f"{paper}|{c}".encode()).hexdigest())[:NEGATIVES_PER_PAPER]
        for concept in others:
            yield {"id": f"{paper}|{concept}", "context": {"paper": paper, "concept": concept, "sampled_as": "negative control: no annotation lists this concept for the paper",
                                                           "question": f"Must a reader already know '{concept}' to follow the paper '{paper}'?", "passages": evidence(paper, [concept])},
                   "choices": ["needed", "not_needed"], "ai_label": "not_needed"}


def _retrieval():
    for file in ("fixtures/retrieval_questions.json", "fixtures/retrieval_questions_blinded.json", "fixtures/retrieval_questions_cot_holdout.json"):
        for q in _load(file)["questions"]:
            yield {"id": q["id"], "context": {"paper": q["paper"], "question": q["question"], "gold_phrase": q["gold"], "passages": evidence(q["paper"], [q["gold"]]), "ask": "Does a passage containing the gold phrase answer the question?"}, "choices": ["valid", "invalid"], "ai_label": "valid"}


def _claims():
    for case in _load("fixtures/claim_grounding.json")["cases"]:
        yield {"id": case["id"], "context": {"passage": case["passage"], "answer": case["answer"], "ask": "Is the answer's claim supported by the passage?"}, "choices": ["supported", "unsupported"], "ai_label": "supported" if case["supported"] else "unsupported"}


def _candidates():
    data = _load("candidate_labels.json")
    for section in ("papers", "papers_returned"):
      for paper, terms in data.get(section, {}).items():
        for term, label in terms.items():
            if section == "papers_returned" and term in data["papers"].get(paper, {}):
                continue
            yield {"id": f"{paper}|{term}", "context": {"paper": paper, "term": term, "labels": data["labels"], "passages": evidence(paper, [term])}, "choices": ["term", "known", "noise"], "ai_label": label}


def _equations():
    for item in _load("fixtures/real_equations.json")["items"]:
        yield {"id": item["id"], "context": {"paper": item["paper"], "expression": item["expression"], "ask": "Is this a mathematical equation or expression a reader would need to interpret?"}, "choices": ["equation", "not_equation"],
               "ai_label": "equation" if item["is_equation"] else "not_equation"}


def _quiz():
    """The practice bank's answer keys: for each question the reviewer sees the stem and its options and says whether the keyed answer is the correct one (the AI's label is that it is). Questions that learners reported are flagged in the context."""
    from backend.tutor import diagnostic
    from backend.tutor.quiz_session import ASKABLE

    for concept in sorted(ASKABLE):
        for number, item in enumerate(ASKABLE[concept], 1):
            identifier = f"{concept}:{number}"
            try:
                options = diagnostic.options_for(identifier)
            except Exception:
                options = []
            yield {"id": identifier, "context": {"concept": concept, "question": item["question"], "options": options, "keyed_answer": item["answer"], "ask": "Is the keyed answer the single correct one?"},
                   "choices": ["key_correct", "key_wrong", "ambiguous"], "ai_label": "key_correct"}


def _misconceptions():
    """The AI-written misconception records: for each, whether the statement is a real, plausible misconception of its concept and whether its remediation sentence is correct."""
    from backend.tutor import misconceptions

    for record in misconceptions.RECORDS:
        yield {"id": record["id"], "context": {"concept": record["concept"], "misconception": record["text"], "remediation": record["remediation"], "provenance": record["provenance"],
                                               "ask": "Is the statement a real misconception a learner of this concept could hold, AND is the remediation sentence correct?"},
               "choices": ["valid", "invalid_misconception", "wrong_remediation"], "ai_label": "valid"}


LABEL_SETS = {"misconceptions": _misconceptions, "quiz": _quiz, "prerequisites": _prerequisites, "retrieval": _retrieval, "claims": _claims, "candidates": _candidates, "equations": _equations}


class ReviewError(ValueError):
    pass


def items(label_set):
    if label_set not in LABEL_SETS:
        raise ReviewError(f"unknown label set {label_set!r}; choose one of {', '.join(sorted(LABEL_SETS))}")
    found = list(LABEL_SETS[label_set]())
    if len({item["id"] for item in found}) != len(found):
        raise ReviewError(f"the {label_set} items do not have unique ids")
    return found


def export_sheet(label_set, reveal_ai=False, priority=None, folder=None, flags=None):
    """The review sheet of a label set. Blind by default: the AI label is absent, and `blind` says so. With `priority` N only the N items `priority_order` ranks first are exported, in that order, each with its rank and
    reasons (a priority for a reviewer's time, not a correctness score)."""
    rows, chosen = [], items(label_set)
    ranking = {}
    if priority is not None:
        if isinstance(priority, bool) or not isinstance(priority, int) or priority < 1:
            raise ReviewError("--priority must be a whole number of at least 1")
        order = priority_order(label_set, folder, flags)[:priority]
        ranking = {r["id"]: (rank, r) for rank, r in enumerate(order, 1)}
        chosen = sorted((i for i in chosen if i["id"] in ranking), key=lambda i: ranking[i["id"]][0])
    for item in chosen:
        row = {"id": item["id"], "context": item["context"], "choices": item["choices"], "decision": None}
        if item["id"] in ranking:
            row["priority"] = {"rank": ranking[item["id"]][0], "reasons": ranking[item["id"]][1]["reasons"], "note": "review priority, not a correctness score"}
        if reveal_ai:
            row["ai_label"] = item["ai_label"]
        rows.append(row)
    return {"format": SHEET, "label_set": label_set, "blind": not reveal_ai, **({"prioritised": priority} if priority is not None else {}), "reviewer": {"name": "", "kind": "human"}, "reviewed_on": "", "items": rows}


W_SENSITIVITY, W_CONTESTED, W_REPORTED = 0.4, 0.3, 0.3  # how much each reason weighs in a priority score (they sum to 1)


def _unit(item):
    context = item["context"]
    return str(context.get("paper") or context.get("concept") or "all")


def priority_order(label_set, folder=None, flags=None):
    """[{id, score, reasons}] of the items still to be settled by people, most worth a reviewer's time first. A PRIORITY, never a measure of whether the AI's label is right: it says where one more human label would
    matter most, from facts that do not reveal which label the AI gave:
    * sensitivity: the items of a small unit (paper, or concept for the quiz) move that unit's score most when they change (1 / the unit's size, scaled to the largest);
    * contested: the people or the AI reviewers already disagree (a dispute), or only one person has looked (a second agreeing person makes it human-reviewed);
    * reported: learners reported the question (`flags`: {question id: reports}) or, for the quiz, an item analysis flagged it.
    Items two or more independent humans agree on are left out. The ranking is deterministic: score, then id."""
    found = items(label_set)
    sizes: dict[str, Any] = {}
    for item in found:
        sizes[_unit(item)] = sizes.get(_unit(item), 0) + 1
    biggest = max((1 / n for n in sizes.values()), default=1)
    store = load_store(label_set, folder)["items"]
    flags = flags or {}
    ranked = []
    for item in found:
        entry = store.get(item["id"])
        status = _status(entry)[0] if entry else "ai_written_unreviewed"
        if status == "human_reviewed":
            continue
        sensitivity = (1 / sizes[_unit(item)]) / biggest
        contested = 1.0 if status == "disputed" else 0.5 if status == "human_single" else 0.0
        if entry and any(r["kind"] == "ai" and r["label"] != entry["ai_label"] for r in entry["reviews"]):
            contested = max(contested, 0.75)
        reported = min(1.0, flags.get(item["id"], 0) / 3)
        reasons = [f"its {_unit(item)} unit has {sizes[_unit(item)]} items, so each moves that score by 1/{sizes[_unit(item)]}"]
        if status == "disputed":
            reasons.append("reviewers disagree and it needs an adjudication")
        elif status == "human_single":
            reasons.append("one person has labelled it; a second independent label settles it")
        if contested == 0.75:
            reasons.append("an AI reviewer's decision differs from the original label")
        if reported:
            reasons.append(f"reported {flags[item['id']]} time(s) as possibly wrong")
        ranked.append({"id": item["id"], "score": round(W_SENSITIVITY * sensitivity + W_CONTESTED * contested + W_REPORTED * reported, 4), "reasons": reasons})
    return sorted(ranked, key=lambda r: (-r["score"], r["id"]))


def _keys_path(folder):
    return Path(folder or REVIEWS) / KEYS


def _key_id(secret):
    return hashlib.sha256(str(secret).encode("utf-8")).hexdigest()[:16]


def _load_keys(folder):
    path = _keys_path(folder)
    if not path.exists():
        return {"format": KEY_FORMAT, "keys": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("format") != KEY_FORMAT:
        raise ReviewError(f"{path} is not a reviewer key file")
    return data


def issue_key(name, folder=None):
    """A reviewer key for `name`, generated here and shown once: only its hash is stored. A human review counts only when its sheet carries a valid key, and each key is one reviewer however many names it is used under, so one person
    cannot be counted as two independent reviewers by typing two names. One key is issued per name. This binds a review to a key the application issued; it cannot prove that two keys were given to two different people."""
    label = " ".join(str(name).split())
    if not label:
        raise ReviewError("a reviewer key needs a reviewer name")
    data = _load_keys(folder)
    if any(entry["name"].lower() == label.lower() for entry in data["keys"].values()):
        raise ReviewError(f"a key was already issued to {label!r}")
    secret = "prk-" + secrets.token_urlsafe(18)
    data["keys"][_key_id(secret)] = {"name": label, "issued_on": date.today().isoformat()}
    path = _keys_path(folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return secret


def verify_key(secret, name, folder=None):
    """The key id of a valid key issued to `name`, else a ReviewError."""
    entry = _load_keys(folder)["keys"].get(_key_id(secret)) if secret else None
    if not entry:
        raise ReviewError("a human review needs a reviewer key issued by this application (python -m backend.prereqai_eval.review --issue-key NAME)")
    if entry["name"].lower() != " ".join(str(name).split()).lower():
        raise ReviewError("this reviewer key was issued to a different reviewer name")
    return _key_id(secret)


def _path(label_set, folder):
    return Path(folder or REVIEWS) / f"{label_set}.json"


def load_store(label_set, folder=None):
    path = _path(label_set, folder)
    if not path.exists():
        return {"format": STORE, "label_set": label_set, "items": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("format") != STORE or data.get("label_set") != label_set:
        raise ReviewError(f"{path} is not the review store of {label_set}")
    return data


def import_sheet(sheet, folder=None, raw=b""):
    """Records the decisions of a filled-in sheet; returns how many were recorded. Refuses (and records nothing) a sheet with an unknown set, id or answer, no reviewer name, an unknown reviewer kind or a bad date."""
    if not isinstance(sheet, dict) or sheet.get("format") != SHEET:
        raise ReviewError("this is not a review sheet")
    label_set = sheet.get("label_set")
    known = {item["id"]: item for item in items(label_set)}
    reviewer = sheet.get("reviewer") or {}
    name, kind = str(reviewer.get("name", "")).strip(), reviewer.get("kind")
    if not name:
        raise ReviewError("the sheet names no reviewer")
    if kind not in KINDS:
        raise ReviewError(f"the reviewer kind must be one of {', '.join(KINDS)}")
    key_id = verify_key(reviewer.get("key"), name, folder) if kind == "human" else ""
    when = str(sheet.get("reviewed_on") or date.today().isoformat())
    try:
        date.fromisoformat(when)
    except ValueError:
        raise ReviewError(f"reviewed_on {when!r} is not a date (YYYY-MM-DD)") from None
    decided = []
    for row in sheet.get("items", []):
        if row.get("id") not in known:
            raise ReviewError(f"unknown item {row.get('id')!r}")
        if row.get("decision") is None:
            continue
        if row["decision"] not in known[row["id"]]["choices"]:
            raise ReviewError(f"item {row['id']!r}: {row['decision']!r} is not one of {known[row['id']]['choices']}")
        decided.append((row["id"], row["decision"]))
    if len({i for i, _ in decided}) != len(decided):
        raise ReviewError("an item is decided twice in one sheet")
    store = load_store(label_set, folder)
    digest = hashlib.sha256(raw).hexdigest() if raw else ""
    for item_id, decision in decided:
        entry = store["items"].setdefault(item_id, {"ai_label": known[item_id]["ai_label"], "reviews": []})
        entry["ai_label"] = known[item_id]["ai_label"]  # the original AI label is kept as it is in the fixture
        mine = [r for r in entry["reviews"] if r["kind"] == kind and ((r.get("key_id") == key_id) if key_id else r["reviewer"].lower() == name.lower())]
        review = {"reviewer": name, "kind": kind, "key_id": key_id, "reviewed_on": when, "label": decision, "source_sha256": digest, "blind": bool(sheet.get("blind", True)), "history": []}
        if mine:
            review["history"] = [*mine[0]["history"], {k: mine[0][k] for k in ("label", "reviewed_on", "source_sha256")}]
            entry["reviews"].remove(mine[0])
        entry["reviews"].append(review)
    path = _path(label_set, folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(store, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return len(decided)


def cohen_kappa(first, second):
    """Cohen's kappa of two equally long label lists; None when it is undefined (no items, or chance agreement is 1)."""
    if not first or len(first) != len(second):
        return None
    total = len(first)
    observed = sum(a == b for a, b in zip(first, second)) / total
    expected = sum((first.count(label) / total) * (second.count(label) / total) for label in set(first) | set(second))
    return None if expected >= 1 else round((observed - expected) / (1 - expected), 4)


def _status(entry):
    humans = {}
    for review in entry["reviews"]:
        if review["kind"] == "human" and review.get("key_id"):  # one reviewer per issued key; a human entry without a key (not made by this application) never counts
            humans[review["key_id"]] = review["label"]
    labels = set(humans.values())
    if not humans:
        return "ai_written_unreviewed", None
    if len(humans) < MIN_HUMANS:
        return "human_single", None
    return ("human_reviewed", next(iter(labels))) if len(labels) == 1 else ("disputed", None)


def summarize(label_set, folder=None):
    """{label_set, items, status counts, human_reviewed, ai_agreement, kappa pairs, disagreements} for a label set."""
    everything = {item["id"]: item for item in items(label_set)}
    store = load_store(label_set, folder)["items"]
    counts = {"ai_written_unreviewed": 0, "human_single": 0, "human_reviewed": 0, "disputed": 0}
    agree = reviewed = 0
    disputes = []
    by_reviewer: dict[str, Any] = {}
    for item_id, item in everything.items():
        entry = store.get(item_id) or {"ai_label": item["ai_label"], "reviews": []}
        status, consensus = _status(entry)
        counts[status] += 1
        if status == "human_reviewed":
            reviewed += 1
            agree += consensus == item["ai_label"]
        if status == "disputed":
            disputes.append({"id": item_id, "labels": {r["reviewer"]: r["label"] for r in entry["reviews"] if r["kind"] == "human" and r.get("key_id")}, "ai_label": item["ai_label"]})
        for review in entry["reviews"]:
            if review["kind"] == "human" and review.get("key_id"):
                by_reviewer.setdefault(review["key_id"], {})[item_id] = review["label"]
    kappas, names = [], sorted(by_reviewer)
    for i, first in enumerate(names):
        for second in names[i + 1:]:
            shared = sorted(set(by_reviewer[first]) & set(by_reviewer[second]))
            kappas.append({"reviewers": [first, second], "items": len(shared), "kappa": cohen_kappa([by_reviewer[first][s] for s in shared], [by_reviewer[second][s] for s in shared])})
    return {"label_set": label_set, "items": len(everything), **counts, "ai_agreement_with_consensus": round(agree / reviewed, 3) if reviewed else None, "kappa": kappas, "disagreements": disputes,
            "ai_reviews": sum(1 for e in store.values() for r in e["reviews"] if r["kind"] == "ai")}


def summary_all(folder=None):
    return {name: summarize(name, folder) for name in sorted(LABEL_SETS)}


def render(reports):
    lines = ["LABEL REVIEW (human-reviewed means at least %d independent humans gave the same label; AI reviews never count)" % MIN_HUMANS]
    for report in reports.values():
        lines.append(f"  {report['label_set']:<14} {report['items']:>4} items: human-reviewed {report['human_reviewed']}, one human {report['human_single']}, disputed {report['disputed']}, provisional (AI only) {report['ai_written_unreviewed']}"
                     + (f"; AI agrees with the consensus on {report['ai_agreement_with_consensus']:.0%}" if report["ai_agreement_with_consensus"] is not None else ""))
        for pair in report["kappa"]:
            lines.append(f"      kappa {pair['reviewers'][0]} / {pair['reviewers'][1]}: {pair['kappa']} over {pair['items']} items")
        for dispute in report["disagreements"][:10]:
            lines.append(f"      disputed {dispute['id']}: {dispute['labels']} (AI: {dispute['ai_label']})")
    total = sum(r["items"] for r in reports.values())
    reviewed = sum(r["human_reviewed"] for r in reports.values())
    lines.append(f"human-validated labels: {reviewed} of {total}; the other {total - reviewed} are provisional" + (" (no person has reviewed any of them yet)" if not reviewed else ""))
    return lines


def consensus(label_set, folder=None):
    """{item id: {"label", "ai_label", "reviewers": [{name, kind, reviewed_on}]}} for the items at least MIN_HUMANS independent humans labelled the same: the human-reviewed ground truth of that label set (empty today)."""
    store = load_store(label_set, folder)["items"]
    found = {}
    for item_id, entry in store.items():
        status, label = _status(entry)
        if status == "human_reviewed":
            found[item_id] = {"label": label, "ai_label": entry["ai_label"], "reviewers": sorted({(r["reviewer"], r["kind"], r["reviewed_on"]) for r in entry["reviews"] if r["kind"] == "human" and r.get("key_id")})}
    return found
