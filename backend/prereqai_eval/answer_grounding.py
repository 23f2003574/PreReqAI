"""End-to-end answer grounding on the 36 real-paper questions (retrieval_questions.json: AI-written, unreviewed, PROVISIONAL): each question goes through the tutor's real answer path, not just the search.

Per answer: it `contains_gold` (the gold phrase appears in the answer), it `abstained` (the tutor said it found no passage), it is `quoted_without_gold` (it quotes the paper but not the gold phrase: right
region at best), or `off_target` (it states built-in text with no quotation and no gold phrase). `citations_verified` is the share of quoted sentences that are an exact part of the text of the page they
cite. The search metric (retrieval_real.py) says whether the right sentence was FOUND; this one says whether the learner is SHOWN it."""
import dataclasses
import re

from . import retrieval_real

_QUOTE = re.compile(r"“([^”]+)”")


def _flat(text):
    return re.sub(r"\s+", " ", str(text).lower()).strip()


def evaluate(papers, data=None):
    """{"questions", "contains_gold", "abstained", "quoted_without_gold", "off_target", "citations_verified", "citations", "status"}; `papers`: {paper id: session id of an analysed paper}."""
    from backend.platform import platform
    from backend.session import TutorMode, session_manager

    data = data or retrieval_real.load()
    counts = {"contains_gold": 0, "abstained": 0, "quoted_without_gold": 0, "off_target": 0}
    quotes = verified = total = 0
    for question in data["questions"]:
        if question["paper"] not in papers:
            continue
        total += 1
        session = session_manager.get(papers[question["paper"]])
        assert session is not None, "the analysed paper has a session"
        result = platform.learning.answer(session=session, paper=session.paper, question=question["question"], mode=TutorMode.INTUITION, topic=None)
        text = " ".join(dataclasses.asdict(r)["answer"] for r in result.get("responses") or [])
        pages = {page.page_number: _flat(page.text) for page in getattr(session.paper, "pages", []) or []}
        everything = " ".join(pages.values())
        for quote in _QUOTE.findall(text):
            quotes += 1
            verified += _flat(quote) in everything
        if _flat(question["gold"]) in _flat(text):
            counts["contains_gold"] += 1
        elif "could not find a passage" in text:
            counts["abstained"] += 1
        elif _QUOTE.search(text):
            counts["quoted_without_gold"] += 1
        else:
            counts["off_target"] += 1
    return {"questions": total, **counts, "citations": quotes, "citations_verified": (verified / quotes if quotes else 1.0), "status": data["status"]}


CLAIMS = retrieval_real.HERE / "fixtures" / "claim_grounding.json"
CLAIMS_HELDOUT = retrieval_real.HERE / "fixtures" / "claim_grounding_heldout.json"  # written after the rules were tuned on CLAIMS and never used to choose a rule or a threshold


def evaluate_claims(data=None):
    """{"cases", "supported", "unsupported", "supported_accepted", "unsupported_rejected", "missed", "false_rejects"} over fixtures/claim_grounding.json: answers that cite a passage validly, half supported by it and half not (flipped negation,
    antonym, swapped entity, added claim, overgeneralisation). `supported_accepted` and `unsupported_rejected` are shares. Rule-based checking (backend/tutor/claim_support.py), measured on AI-written cases the rules were developed against: NOT a
    measure of semantic entailment."""
    import json

    from backend.tutor import claim_support

    data = data or json.loads(CLAIMS.read_text(encoding="utf-8"))
    supported = [c for c in data["cases"] if c["supported"]]
    unsupported = [c for c in data["cases"] if not c["supported"]]
    accepted = [c["id"] for c in supported if not claim_support.check(c["answer"], [c["passage"]])]
    rejected = [c["id"] for c in unsupported if claim_support.check(c["answer"], [c["passage"]])]
    verdicts = {v: 0 for v in claim_support.VERDICTS}
    for case in data["cases"]:
        for item in claim_support.assess(case["answer"], [case["passage"]]):
            verdicts[item["verdict"]] += 1
    return {"verdicts": verdicts, "cases": len(data["cases"]), "supported": len(supported), "unsupported": len(unsupported), "supported_accepted": len(accepted) / len(supported), "unsupported_rejected": len(rejected) / len(unsupported),
            "false_rejects": [c["id"] for c in supported if c["id"] not in accepted], "missed": [c["id"] for c in unsupported if c["id"] not in rejected], "status": data["status"]}


CLAIM_VERDICTS = retrieval_real.HERE / "fixtures" / "claim_verdicts_fresh.json"


def evaluate_verdicts(data=None):
    """Typed verdicts (claim_support.assess) against fixtures/claim_verdicts_fresh.json: {"cases", "accuracy", "confusion": {label: {verdict: n}}, "false_accepted", "unsupported_rejected", "supported_accepted", "interval"}.
    AI-written, tuning data after the first scoring (see the fixture's provenance), so it measures the rules it was used on, not generalisation."""
    import json

    from backend.tutor import claim_support

    data = data or json.loads(CLAIM_VERDICTS.read_text(encoding="utf-8"))
    confusion: dict[str, dict[str, int]] = {l: {v: 0 for v in claim_support.VERDICTS} for l in claim_support.VERDICTS}
    false_accepted, false_rejected = [], []
    for case in data["cases"]:
        got = claim_support.assess(case["answer"], [case["passage"]])
        verdict = got[0]["verdict"] if got else claim_support.INSUFFICIENT
        confusion[case["label"]][verdict] += 1
        if case["label"] != claim_support.SUPPORTED and verdict == claim_support.SUPPORTED:
            false_accepted.append(case["id"])
        if case["label"] == claim_support.SUPPORTED and verdict != claim_support.SUPPORTED:
            false_rejected.append(case["id"])
    n = len(data["cases"])
    correct = sum(confusion[l][l] for l in confusion)
    unsupported = sum(sum(row.values()) for l, row in confusion.items() if l != claim_support.SUPPORTED)
    supported = sum(confusion[claim_support.SUPPORTED].values())
    return {"cases": n, "accuracy": correct / n, "confusion": confusion, "false_accepted": false_accepted, "false_rejected": false_rejected,
            "unsupported_rejected": 1 - len(false_accepted) / unsupported, "supported_accepted": 1 - len(false_rejected) / supported, "unsupported": unsupported, "supported": supported, "status": data["status"]}
