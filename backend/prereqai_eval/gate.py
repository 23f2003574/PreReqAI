"""The regression gate: `python -m backend.prereqai_eval --gate` scores the pipeline on gold data that ships with the repository and fails (exit code 1) when a score falls below its floor in
thresholds.json. Offline and deterministic (no network, no model, no randomness): the same code gives the same numbers.

Five groups, reported apart (the fifth, heldout_invariants, is in heldout.py):
* text_fixtures: the labelled text fixtures of the evaluation harness (concept and prerequisite scores);
* synthetic_pdf: generated academic PDFs with known headings, roles, concepts and covered prerequisites (written for this repository, so a score on them is evidence about the pipeline's logic,
  not about real papers), run through the whole pipeline;
* synthetic_evidence: on the same PDFs, the evidence passages (backend/evidence.py): every annotated concept has one, every one is an exact quotation of the page it cites, none is chart residue;
* real_papers_provisional: the three CC BY papers of the real-paper benchmark. Their annotations were approved by an AI, not a human, so these floors are PROVISIONAL: they guard against
  regressions on real text but are not validated ground truth, and nothing here counts an annotation that is pending or approved only by an AI as human-reviewed."""
from typing import Any
import json
import tempfile
from pathlib import Path

THRESHOLDS = Path(__file__).with_name("thresholds.json")


from . import uncertainty  # noqa: E402


def load_thresholds(path=THRESHOLDS):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("format") != "prereqai-gate-thresholds":
        raise ValueError(f"{path} is not a gate thresholds file")
    return data


STRUCTURAL = "an all-or-nothing invariant or a count, not a rate over sampled items"


def _check(checks, group, metric, value, floor, detail="", n=None, n_note=None):
    """One check. `n` is the number of items the value rests on; a check with no sampled items says why in `n_note` (it is never left blank, see test_prereqai_gate_statistics)."""
    entry = {"group": group, "metric": metric, "value": round(value, 3), "threshold": floor, "passed": value >= floor, "detail": detail}
    if n:
        entry["n"] = int(n)
    else:
        entry["n_note"] = n_note or STRUCTURAL
    checks.append(entry)


def _pr(part, *keys):
    """The number of items a precision/recall/f1 count dict rests on: tp + fp (precision), tp + fn (recall), all three (f1)."""
    return sum(part.get(key, 0) for key in keys)


def evidence_scores(fixtures=None):
    """Evidence passage quality on the generated PDFs, where the truth is known: the share of annotated concepts with at least one passage, and the share of passages that are exact
    quotations of the page they cite, free of residue, mention their concept and carry a page."""
    from backend.concepts.concept_registry import ConceptRegistry
    from backend.evidence import _pattern, build_evidence, residue_share
    from backend.pipeline import ResearchPaperPipeline

    from .pdf_eval import FIXTURES, write_fixture_pdfs

    registry = {c.name: c for c in ConceptRegistry().all()}
    wanted = found = passages = exact = clean = mentions = paged = 0
    missing = []
    with tempfile.TemporaryDirectory() as directory:
        for fixture_id, path in write_fixture_pdfs(directory, fixtures).items():
            fixture = next(f for f in (fixtures or FIXTURES) if f["id"] == fixture_id)
            paper = ResearchPaperPipeline().run(str(path)).paper
            pages = {p.page_number: p.text for p in paper.pages}
            evidence = build_evidence(paper)
            for concept in fixture["concepts"]:
                wanted += 1
                if evidence.get(concept):
                    found += 1
                else:
                    missing.append(f"{fixture_id}: {concept}")
                for passage in evidence.get(concept, []):
                    passages += 1
                    exact += passage["sentence"] in pages.get(passage["page_number"], "")
                    clean += residue_share(passage["sentence"]) <= 0.35
                    mentions += bool(_pattern(registry[concept]).search(passage["sentence"]))
                    paged += passage["page_number"] is not None
    share = lambda part, whole: part / whole if whole else 1.0
    return {"concept_coverage": share(found, wanted), "exact_quotation": share(exact, passages), "residue_free": share(clean, passages), "mentions_concept": share(mentions, passages),
            "page_known": share(paged, passages), "missing": missing, "passages": passages, "concepts": wanted}


def heldout_checks(checks, floors, manifest=None):
    """Add one check per held-out invariant (the share of papers where it holds must reach its floor, 1.0: every paper) and return the held-out report, or None when its manifest is unusable
    (then the failure is a check of its own, with the reasons)."""
    from . import heldout

    try:
        report = heldout.run_heldout(manifest or heldout.DEFAULT_MANIFEST)
    except heldout.HeldoutError as error:
        checks.append({"group": "heldout_invariants", "metric": "manifest", "value": 0.0, "threshold": 1.0, "passed": False, "detail": "; ".join(error.problems)})
        return None
    for name in heldout.INVARIANTS:
        broken = [f"{row['id']}: {message}" for row in report["papers"] for message in row["violations"][name]]
        _check(checks, "heldout_invariants", name, report["invariants"][name], floors.get(name, 1.0), "; ".join(broken[:6]) + (f"; and {len(broken) - 6} more" if len(broken) > 6 else ""), n=len(report["papers"]))
    caught = [flag for row in report["papers"] for flag in (row.get("self_test") or {}).values()]
    missed = [f"{row['id']}: {name} was not reported" for row in report["papers"] for name, flag in (row.get("self_test") or {}).items() if not flag]
    _check(checks, "heldout_invariants", "gate_detects_degradation", (sum(caught) / len(caught)) if caught else 0.0, 1.0, "; ".join(missed) or "no paper passed, so the degradation self-test did not run", n=len(caught))
    return report


def retrieval_checks(checks, manifest=None):
    """Retrieval checks on the held-out papers, by comparing systems with each other so no absolute score has to be guessed: the hybrid search must recall at least as many gold passages as the
    lexical one it extends, and every passage either returns must be an exact quotation of its page. Returns the measurements, or None when the papers cannot be analysed."""
    from . import heldout, retrieval_benchmark
    from backend.pipeline import ResearchPaperPipeline

    try:
        papers = [ResearchPaperPipeline().run(p["pdf_path"]).paper for p in heldout.load_manifest(manifest or heldout.DEFAULT_MANIFEST)]
    except heldout.HeldoutError as error:
        checks.append({"group": "retrieval", "metric": "papers", "value": 0.0, "threshold": 1.0, "passed": False, "detail": "; ".join(error.problems)})
        return None
    report = retrieval_benchmark.evaluate(papers)
    lexical, hybrid = report["systems"]["lexical"], report["systems"]["hybrid"]
    detail = (f"{report['questions']} questions: lexical recall@{report['k']} {lexical['recall_at_k']:.3f}, hybrid {hybrid['recall_at_k']:.3f}; by style lexical {lexical['recall_by_style']}, "
              f"hybrid {hybrid['recall_by_style']}")
    _check(checks, "retrieval", "hybrid_recall_not_below_lexical", round(hybrid["recall_at_k"], 3), round(lexical["recall_at_k"], 3), detail, n=report["questions"])  # both rounded as the report prints them, so the check and the report agree
    _check(checks, "retrieval", "quotations_verified", min(lexical["quotations_verified"], hybrid["quotations_verified"]), 1.0, detail, n_note="the share of returned passages that are exact quotations; the passage count is not kept")
    _check(checks, "retrieval", "questions_generated", float(report["questions"]), 6.0, detail)
    return report


def absolute_retrieval_checks(checks, report, floors):
    """Absolute floors for the hybrid search on the real papers, so retrieval cannot get much worse while still being "not below lexical": overall recall@K and MRR, and recall@K per paper (a paper
    with no floor listed is held only to the overall ones). The floors in thresholds.json sit one question below what was measured (recall) or a little below it (MRR): a regression guard on 36
    AI-written, unreviewed questions, not evidence that retrieval is good or that the questions are right."""
    hybrid = report["systems"]["hybrid"]
    detail = f"{report['questions']} AI-written, unreviewed questions; hybrid recall@{report['k']} {hybrid['recall_at_k']:.3f}, MRR {hybrid['mrr']:.3f}"
    for metric, value in (("hybrid_recall_at_k", hybrid["recall_at_k"]), ("hybrid_mrr", hybrid["mrr"])):
        if metric in floors:  # no floor configured, no check: a floor is never invented
            _check(checks, "retrieval_real", metric, value, floors[metric], detail, n=report["questions"])
    for paper_id, floor in sorted((floors.get("hybrid_recall_by_paper") or {}).items()):
        row = hybrid["by_paper"].get(paper_id)
        if row is not None:
            _check(checks, "retrieval_real", f"hybrid_recall:{paper_id}", row["recall_at_k"], floor, f"{paper_id}: {row['questions']} questions, recall@{report['k']} {row['recall_at_k']}, MRR {row['mrr']}; {detail}", n=row["questions"])


BASELINE_OUTCOMES = Path(__file__).resolve().parent / "fixtures" / "baseline_outcomes.json"
REGRESSION_MARGIN = 3  # a net loss of this many baseline hits fails the gate: 3 of 36 questions is the smallest change the gate is built to see (about 8 points of recall)
ALPHA = 0.05


def paired_outcome_check(checks, group, outcomes, path=BASELINE_OUTCOMES, key="retrieval_real"):
    """Paired comparison with the recorded per-question outcomes (fixtures/baseline_outcomes.json): the same questions, the same search, so each question is one pair. `lost` = answered at the baseline and
    not now, `gained` = the reverse. The check fails when `lost - gained` reaches REGRESSION_MARGIN, or when the exact McNemar test (uncertainty.mcnemar_exact, one-sided) gives p <= ALPHA. The margin exists because with
    this few discordant pairs the test alone cannot flag 3 lost questions (one-sided p 0.125); the retrieval is deterministic, so a lost question is a change in the code, not sampling noise. Both numbers are reported and
    a p above ALPHA is never described as evidence of no change. A question missing from `outcomes` counts as lost."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))["groups"].get(key, {}).get(group)
    if data is None:
        checks.append({"group": "retrieval_real", "metric": f"paired_vs_baseline:{group}", "value": 0.0, "threshold": 1.0, "passed": False, "detail": f"no recorded baseline for {group}", "n_note": "no baseline"})
        return None
    base = data["outcomes"]
    lost = sorted(i for i, hit in base.items() if hit and not outcomes.get(i, False))
    gained = sorted(i for i, hit in outcomes.items() if hit and not base.get(i, False))
    test = uncertainty.mcnemar_exact(len(lost), len(gained))
    failed = len(lost) - len(gained) >= REGRESSION_MARGIN or test["p_one_sided"] <= ALPHA
    detail = (f"{len(base)} paired questions; lost {len(lost)} {lost}, gained {len(gained)} {gained}; exact McNemar one-sided p {test['p_one_sided']}, two-sided {test['p_two_sided']} (fails at net loss >= "
              f"{REGRESSION_MARGIN} or p <= {ALPHA}; with {test['discordant']} changed questions a p above {ALPHA} is not evidence that nothing changed)")
    checks.append({"group": "retrieval_real", "metric": f"paired_vs_baseline:{group}", "value": 0.0 if failed else 1.0, "threshold": 1.0, "passed": not failed, "detail": detail, "n": len(base), "paired": {"lost": lost, "gained": gained, **test}})
    return test


def record_baseline(path=BASELINE_OUTCOMES):
    """Writes the current per-question outcomes of the hybrid search as the new baseline (run after a deliberate, reviewed change: python -c "from backend.prereqai_eval import gate; gate.record_baseline()")."""
    from . import retrieval_real

    main = retrieval_real.load()
    blinded = retrieval_real.load(retrieval_real.BLINDED_QUESTIONS)
    groups = {}
    for name, data in (("main", main), ("blinded", blinded)):
        report = retrieval_real.evaluate(_real_papers({q["paper"] for q in data["questions"]}), data)
        groups[name] = {"system": "hybrid", "k": report["k"], "outcomes": report["systems"]["hybrid"]["outcomes"]}
    Path(path).write_text(json.dumps({"format": "prereqai-baseline-outcomes", "note": "Per-question hit@k of the hybrid search on AI-written, unreviewed questions (provisional labels, not independent ground truth). The gate compares the current run with these pairwise.", "groups": {"retrieval_real": groups}}, indent=1, sort_keys=True) + "\n", encoding="utf-8")


_PAPERS: dict = {}


def _real_papers(paper_ids):
    """{paper id: analysed Paper} of the real PDFs shipped for `paper_ids`, analysed once per process (the retrieval and mathematics checks share them)."""
    from backend.pipeline import ResearchPaperPipeline

    from . import retrieval_real

    for paper_id, path in retrieval_real.pdf_paths(paper_ids).items():
        if paper_id not in _PAPERS:
            _PAPERS[paper_id] = ResearchPaperPipeline().run(path).paper
    return {paper_id: _PAPERS[paper_id] for paper_id in retrieval_real.pdf_paths(paper_ids)}


def real_math_checks(checks, floors, papers=None):
    """The mathematical stage on equations extracted from the real PDFs (math_eval.evaluate_real): extraction precision and recall against the annotated items, and the subtopic rules' precision and recall on the
    annotated equations. The annotations are AI-written, provisional and unreviewed, and the rules were improved against them, so the floors guard against regression and prove nothing about unseen papers."""
    from . import math_eval

    try:
        papers = papers if papers is not None else _real_papers({item["paper"] for item in math_eval.load_real()["items"]})
    except Exception as error:  # a paper that cannot be analysed is a failed check, never a crash of the gate
        checks.append({"group": "math_real", "metric": "papers", "value": 0.0, "threshold": 1.0, "passed": False, "detail": f"{type(error).__name__}: {error}"})
        return None
    report = math_eval.evaluate_real(papers)
    detail = (f"{report['annotated_equations']} AI-annotated equations over {len(report['papers'])} real papers (provisional, unreviewed); {report['tp']} true, {report['fp']} false positive, {report['fn']} missed pairs; "
              f"{len(report['false_extractions'])} non-equations extracted, {len(report['unannotated'])} extracted items unannotated")
    for metric in ("precision", "recall", "extraction_precision", "extraction_recall"):
        if metric in floors:  # no floor configured, no check: a floor is never invented
            _check(checks, "math_real", metric, report[metric], floors[metric], detail)
    if "annotated_equations" in floors:
        _check(checks, "math_real", "annotated_equations", float(report["annotated_equations"]), float(floors["annotated_equations"]), "the annotated real-equation set must not shrink")
    return report


def real_retrieval_checks(checks, floors, searches=None):
    """Retrieval on the six real papers (retrieval_real.py): per paper the hybrid search must recall at least as many gold phrases as the lexical one, every returned passage must be an exact quotation,
    and the question set must not shrink; the hybrid search must also reach the absolute floors of `absolute_retrieval_checks`. `searches` replaces the two searches (a test uses it to prove a degraded retriever fails). Returns
    the measurements, or None when the papers cannot be analysed."""
    from . import retrieval_real

    data = retrieval_real.load()
    try:
        papers = _real_papers({q["paper"] for q in data["questions"]})
    except Exception as error:  # a paper that cannot be analysed is a failed check, never a crash of the gate
        checks.append({"group": "retrieval_real", "metric": "papers", "value": 0.0, "threshold": 1.0, "passed": False, "detail": f"{type(error).__name__}: {error}"})
        return None
    report = retrieval_real.evaluate(papers, data, searches=searches)
    absolute_retrieval_checks(checks, report, floors)
    if searches is None and "outcomes" in report["systems"]["hybrid"]:  # a stand-in report without per-question outcomes (a test double) has nothing to pair
        paired_outcome_check(checks, "main", report["systems"]["hybrid"]["outcomes"])
    lexical, hybrid = report["systems"]["lexical"], report["systems"]["hybrid"]
    detail = (f"{report['questions']} questions over {len(report['papers'])} papers, recall@{report['k']} lexical {lexical['recall_at_k']:.3f} hybrid {hybrid['recall_at_k']:.3f}, MRR lexical "
              f"{lexical['mrr']:.3f} hybrid {hybrid['mrr']:.3f}, gold phrase in extracted text {report['gold_in_text']:.3f}")
    for paper_id in report["papers"]:
        a, b = lexical["by_paper"][paper_id]["recall_at_k"], hybrid["by_paper"][paper_id]["recall_at_k"]
        _check(checks, "retrieval_real", f"hybrid_not_below_lexical:{paper_id}", b, a, f"{paper_id}: lexical {a}, hybrid {b}; {detail}", n=hybrid["by_paper"][paper_id].get("questions"))
    _check(checks, "retrieval_real", "quotations_verified", min(lexical["quotations_verified"], hybrid["quotations_verified"]), 1.0, detail, n_note="the share of returned passages that are exact quotations; the passage count is not kept")
    if "no_fusion_loss" in floors and searches is None:  # a gold sentence that one search ranks in the first k must not be lost by the fusion (retrieval_real.classify_failures)
        lost = [row for row in retrieval_real.classify_failures(papers, data) if row["class"] == "fusion_loss"]
        _check(checks, "retrieval_real", "no_fusion_loss", 0.0 if lost else 1.0, floors["no_fusion_loss"], "; ".join(f"{row['paper']}: {row['question']}" for row in lost) or "no question is lost by the fusion", n=report["questions"])
    _check(checks, "retrieval_real", "questions", float(report["questions"]), float(floors.get("questions", 30)), "the real-paper question set must not shrink: " + detail)
    if searches is None and "cot_holdout_hybrid_recall_at_k" in floors:  # 12 Chain-of-Thought questions nobody tuned against (the 6 tune-set ones are that paper's worst)
        held = retrieval_real.evaluate_holdout()
        _check(checks, "retrieval_real", "cot_holdout_hybrid_recall_at_k", held["systems"]["hybrid"]["recall_at_k"], floors["cot_holdout_hybrid_recall_at_k"], "12 untuned Chain-of-Thought questions: " + "; ".join(m["question"] for m in held["misses"]), n=held["questions"])
        _check(checks, "retrieval_real", "cot_holdout_quotations_verified", held["systems"]["hybrid"]["quotations_verified"], 1.0, "every returned passage is an exact quotation", n_note="the share of returned passages that are exact quotations; the passage count is not kept")
    if searches is None and "blinded_hybrid_recall_at_k" in floors:  # the blinded questions (24, written before the query expansion and never tuned against)
        blinded = retrieval_real.evaluate(_real_papers({q["paper"] for q in retrieval_real.load(retrieval_real.BLINDED_QUESTIONS)["questions"]}), retrieval_real.load(retrieval_real.BLINDED_QUESTIONS))["systems"]["hybrid"]
        _check(checks, "retrieval_real", "blinded_hybrid_recall_at_k", blinded["recall_at_k"], floors["blinded_hybrid_recall_at_k"], "24 blinded questions on the three held-out papers", n=24)
        paired_outcome_check(checks, "blinded", blinded["outcomes"])
        _check(checks, "retrieval_real", "blinded_hybrid_mrr", blinded["mrr"], floors.get("blinded_hybrid_mrr", 0.0), "24 blinded questions on the three held-out papers", n=24)
    return report


def math_checks(checks, floors):
    """Precision and recall of the mathematical-subtopic rules on the labelled equations (math_eval.py). The equations are AI-written and unreviewed, not extracted from real PDFs: the floors guard the
    rules against regressions, they say nothing about real papers (those are reported as not annotated)."""
    from . import math_eval

    report = math_eval.evaluate()
    detail = f"{report['equations']} equations ({report['status']}); false positives {report['false_positives'][:5]}; false negatives {report['false_negatives'][:5]}"
    _check(checks, "math_subtopics", "precision", report["precision"], floors.get("precision", 0.97), detail, n=report["equations"])
    _check(checks, "math_subtopics", "recall", report["recall"], floors.get("recall", 0.97), detail, n=report["equations"])
    _check(checks, "math_subtopics", "equations", float(report["equations"]), float(floors.get("equations", 30)), "the labelled equation set must not shrink")


def claim_grounding_checks(checks, floors):
    """The claim-level verifier on 46 adversarial answers that cite a valid passage (answer_grounding.evaluate_claims): the share of supported answers accepted and of unsupported ones rejected. Rule-based, AI-written cases."""
    from . import answer_grounding

    report = answer_grounding.evaluate_claims()
    detail = f"{report['cases']} cases ({report['status']}); false rejects {report['false_rejects']}, missed {report['missed']}; claim verdicts {report['verdicts']}"
    _check(checks, "claim_grounding", "supported_accepted", report["supported_accepted"], floors.get("supported_accepted", 0.9), detail, n=report["supported"])
    _check(checks, "claim_grounding", "unsupported_rejected", report["unsupported_rejected"], floors.get("unsupported_rejected", 0.9), detail, n=report["unsupported"])
    return report


def claim_grounding_heldout_checks(checks, floors):
    """The same verifier on cases written after its rules were tuned (fixtures/claim_grounding_heldout.json): reported apart so a gain on the tuning cases is never reported as a gain. Few cases, wide intervals."""
    import json

    from . import answer_grounding

    report = answer_grounding.evaluate_claims(json.loads(answer_grounding.CLAIMS_HELDOUT.read_text(encoding="utf-8")))
    detail = f"{report['cases']} held-out cases ({report['status']}); false rejects {report['false_rejects']}, missed {report['missed']}"
    _check(checks, "claim_grounding_heldout", "supported_accepted", report["supported_accepted"], floors.get("supported_accepted", 0.75), detail, n=report["supported"])
    _check(checks, "claim_grounding_heldout", "unsupported_rejected", report["unsupported_rejected"], floors.get("unsupported_rejected", 0.6), detail, n=report["unsupported"])
    return report


def claim_verdict_checks(checks, floors):
    """Typed verdicts on 24 AI-written cases (8 supported, 8 contradicted, 8 insufficient evidence): accuracy, and the two acceptance rates. Tuning data after its first scoring (the fixture says so), so a floor here pins today's result."""
    from . import answer_grounding

    report = answer_grounding.evaluate_verdicts()
    detail = f"{report['cases']} cases ({report['status']}); confusion {report['confusion']}; accepted although unsupported {report['false_accepted']}, rejected although supported {report['false_rejected']}"
    _check(checks, "claim_verdicts", "accuracy", report["accuracy"], floors.get("accuracy", 0.8), detail, n=report["cases"])
    _check(checks, "claim_verdicts", "unsupported_rejected", report["unsupported_rejected"], floors.get("unsupported_rejected", 0.85), detail, n=report["unsupported"])
    _check(checks, "claim_verdicts", "supported_accepted", report["supported_accepted"], floors.get("supported_accepted", 0.8), detail, n=report["supported"])
    return report


def misconception_reach_checks(checks, floors):
    """The share of misconception records some question offers as an option (misconception_reach.py): an unreachable record can never be diagnosed."""
    from . import misconception_reach

    report = misconception_reach.evaluate()
    detail = f"{report['reachable']} of {report['records']} records reachable through {report['questions']} questions (AI-written, unreviewed); unreachable {report['unreachable'][:6]}"
    _check(checks, "misconception_reach", "reachable_share", report["share"], floors.get("reachable_share", 1.0), detail, n=report["records"])
    _check(checks, "misconception_reach", "concepts_with_a_reachable_record", 1 - len(report["concepts_without_reachable"]) / report["concepts"], floors.get("concepts_with_a_reachable_record", 1.0), detail, n=report["concepts"])
    relevance = misconception_reach.distractor_relevance()  # are the wrong options on the question's topic? (counts over AI-written, unreviewed records)
    wrong, foreign = relevance["wrong_options"], relevance["foreign"]
    detail = (f"{wrong} wrong options of {relevance['questions']} questions: {foreign} from another concept (fewest possible with the records that exist: {relevance['foreign_floor']}), {relevance['foreign_topical']} of those on the question's topic, "
              f"{relevance['names_other_concept']} naming a concept the question does not, {relevance['topical']} sharing a content term with the question")
    _check(checks, "misconception_reach", "wrong_options_on_topic", relevance["topical_share"], floors.get("wrong_options_on_topic", 0.97), detail, n=wrong)
    _check(checks, "misconception_reach", "foreign_options_on_topic", relevance["foreign_topical"] / foreign if foreign else 1.0, floors.get("foreign_options_on_topic", 0.99), detail, n=foreign or None)
    _check(checks, "misconception_reach", "options_not_naming_another_concept", 1 - relevance["names_other_concept"] / wrong, floors.get("options_not_naming_another_concept", 0.86), detail, n=wrong)
    _check(checks, "misconception_reach", "no_avoidable_foreign_options", 1 - (foreign - relevance["foreign_floor"]) / wrong, floors.get("no_avoidable_foreign_options", 1.0), detail, n=wrong)
    return report


def fixture_lock_checks(checks):
    """Every protected held-out fixture still matches its registered hash (fixture_lock.py). Not configurable: no floor or setting can switch it off."""
    from . import fixture_lock

    problems = fixture_lock.check()
    protected = fixture_lock.protected_files()
    _check(checks, "fixture_locks", "held_out_fixtures_unchanged", 0.0 if problems else 1.0, 1.0, "; ".join(problems) or f"{len(protected)} protected fixtures match their locks", n=len(protected))


def answer_grounding_checks(checks, floors):
    """The real-paper questions through the tutor's whole answer path (answer_grounding.py): how many answers show the gold phrase, how many are built-in text with no quotation, and that every quotation is exact."""
    from . import answer_grounding, retrieval_real
    from backend.platform import platform

    data = retrieval_real.load()
    try:
        sessions = {paper_id: platform.analyze(path)["session_id"] for paper_id, path in retrieval_real.pdf_paths({q["paper"] for q in data["questions"]}).items()}
        report = answer_grounding.evaluate(sessions, data)
    except Exception as error:
        checks.append({"group": "answer_grounding", "metric": "answers", "value": 0.0, "threshold": 1.0, "passed": False, "detail": f"{type(error).__name__}: {error}"})
        return None
    detail = (f"{report['questions']} questions ({report['status']}): {report['contains_gold']} contain the gold phrase, {report['abstained']} abstained, {report['quoted_without_gold']} quote without it, "
              f"{report['off_target']} off target; {report['citations']} quotations")
    _check(checks, "answer_grounding", "contains_gold", float(report["contains_gold"]), float(floors.get("contains_gold", 0)), detail)
    _check(checks, "answer_grounding", "citations_verified", report["citations_verified"], float(floors.get("citations_verified", 1.0)), detail, n=report["citations"])
    _check(checks, "answer_grounding", "no_off_target", float(-report["off_target"]), float(-floors.get("max_off_target", 36)), detail)
    return report


def real_prerequisite_checks(checks, floors, papers=None):
    """Precision and recall of the prerequisites recommended for the six real papers against AI-written, provisional annotations (prerequisite_eval.py). The floors were set after the first measurement and guard
    against regression; the false positives and negatives are named in the detail."""
    from . import prerequisite_eval

    data = prerequisite_eval.load()
    try:
        papers = papers if papers is not None else _real_papers(set(data["papers"]))
    except Exception as error:  # a paper that cannot be analysed is a failed check, never a crash of the gate
        checks.append({"group": "prerequisites_real", "metric": "papers", "value": 0.0, "threshold": 1.0, "passed": False, "detail": f"{type(error).__name__}: {error}"})
        return None
    report = prerequisite_eval.evaluate(papers, data)
    detail = (f"{len(report['papers'])} real papers, provisional AI annotations: {report['tp']} true, {report['fp']} false positive, {report['fn']} missed; "
              + "; ".join(f"{pid}: +{row['false_positives']} -{row['false_negatives']}" for pid, row in report["papers"].items()))
    for metric in ("precision", "recall"):
        if metric in floors:  # no floor configured, no check: a floor is never invented
            _check(checks, "prerequisites_real", metric, report[metric], floors[metric], detail)
    if "papers" in floors:
        _check(checks, "prerequisites_real", "papers", float(len(report["papers"])), float(floors["papers"]), "the annotated paper set must not shrink")
    return report


def negative_control_checks(checks, floors):
    """Non-machine-learning documents that reuse words the registry knows must yield no concept and no prerequisite (negative_controls.py); a control that does is named in the detail."""
    from . import negative_controls

    report = negative_controls.evaluate()
    leaked = "; ".join(f"{name}: {row['concepts']} {row['prerequisites']}" for name, row in report["controls"].items() if row["concepts"] or row["prerequisites"])
    _check(checks, "negative_controls", "clean_share", report["clean"], floors.get("clean_share", 1.0), leaked or f"{len(report['controls'])} controls, all clean", n=len(report["controls"]))
    return report


def domain_control_checks(checks, floors):
    """21 non-ML documents from other fields must stay clean and 2 ML positives keep their concepts (domain_controls.py); tuning data, with the leaks and the per-field result in the detail."""
    from . import domain_controls

    report = domain_controls.evaluate()
    fields = "; ".join(f"{field} {row['clean']}/{row['documents']}" for field, row in sorted(report["by_field"].items()))
    detail = f"{report['clean']} of {report['negatives']} clean ({fields}); leaks {report['leaks']}"
    _check(checks, "domain_controls", "clean_share", report["clean_share"], floors.get("clean_share", 0.8), detail, n=report["negatives"])
    _check(checks, "domain_controls", "positives_kept", report["positives_kept"], floors.get("positives_kept", 1.0), "expected concepts of two machine-learning documents", n=10)
    return report


def caption_checks(checks, floors):
    """Figures and tables the extractors return must agree with the papers' own captions (caption_eval.py); table_rows is a recorded weakness (borderless tables have no extracted rows), not a quality claim."""
    from . import caption_eval

    report = caption_eval.evaluate()
    worst = "; ".join(f"{name}: missed {row['missed']}, phantom {row['phantom']}" for name, row in report["papers"].items() if row["missed"] or row["phantom"])
    for metric in ("label_agreement", "phantom_free", "figure_located", "table_rows", "grid_table_rows"):  # table_rows (all captions) stays as the traceable older number; grid_table_rows counts only numeric grids
        n = report.get("grid_captions") if metric == "grid_table_rows" else report.get("table_captions") if metric == "table_rows" else len(report["papers"])
        _check(checks, "captions", metric, report[metric], floors.get(metric, 1.0), worst or f"{len(report['papers'])} papers", n=n)
    if "prose_sample_rows" in floors:  # example boxes read as labelled records (record_tables.py); the floor was set from the benchmark PDFs, the held-out share is reported in the detail, never tuned on
        held = (report.get("sets") or {}).get("heldout") or {}
        _check(checks, "captions", "prose_sample_rows", report["prose_sample_rows"], floors["prose_sample_rows"],
               f"{report['prose_sample_with_rows']} of {report['prose_sample_captions']} prose-sample captions have rows; held-out: {held.get('prose_sample_with_rows', 0)} of {held.get('prose_sample_captions', 0)}", n=report.get("prose_sample_captions"))
    if "real_cell_recall" in floors:  # hand-transcribed cells of two tightly set tables of a real paper (table_eval.evaluate_real): few tables, so a regression guard on the column splitting, not a general fidelity claim
        from . import table_eval

        real = table_eval.evaluate_real()
        for metric in ("recall", "precision"):
            _check(checks, "captions", f"real_cell_{metric}", real[metric], floors[f"real_cell_{metric}"], f"{real['cells']} gold cells in {real['tables']} tables of one paper", n=real["cells"])
    if "cell_provenance" in floors:  # the declared invariants: every cell word is on the cited page inside its row's box, equal column counts, every row has a box (geometry_tables.integrity_violations)
        violations = report.get("cell_violations")  # a report that did not measure it fails the check rather than passing it
        _check(checks, "captions", "cell_provenance", 0.0 if violations is None or violations else 1.0, floors["cell_provenance"], f"{violations} violations over {report.get('tables_checked')} tables with row provenance", n=report.get("tables_checked"))
    return report


def graph_checks(checks, floors):
    """The prerequisite graph: it must validate (no unknown target, cycle, duplicate or target without study hours) and the share of registry concepts with a rule must reach its floor; the concepts
    without a rule are named, because their prerequisites are unknown, not absent."""
    from backend.prerequisites import prerequisite_graph

    problems = prerequisite_graph.validate(prerequisite_graph.entries())
    _check(checks, "prerequisite_graph", "graph_valid", 0.0 if problems else 1.0, floors.get("graph_valid", 1.0), "; ".join(problems[:6]))
    covered = prerequisite_graph.coverage()
    _check(checks, "prerequisite_graph", "rule_coverage", covered["ratio"], floors.get("rule_coverage", 0.98), f"{covered['with_rules']} of {covered['concepts']} registry concepts have a rule; without: {covered['without_rules']}", n=covered["concepts"])


def mastery_sim_checks(checks, floors):
    """The mastery estimate on simulated learners (mastery_sim.py): the share of guessers, partial knowers and one-sitting crammers it does NOT declare mastered, and the share of real knowers it does. Simulated, not real learners."""
    from . import mastery_sim

    report = mastery_sim.evaluate()
    for metric, value in (("no_false_mastery_guesser", 1.0 - report["false_mastery_guesser"]), ("no_false_mastery_partial", 1.0 - report["false_mastery_partial"]),
                          ("no_false_mastery_crammer", 1.0 - report["false_mastery_crammer"]), ("no_false_mastery_high_confidence_guesser", 1.0 - report["false_mastery_high_confidence_guesser"]), ("true_mastery_knower", report["true_mastery_knower"]),
                          ("no_false_mastery_partial_mixed", 1.0 - report["mixed_false_mastery_partial"]), ("no_false_mastery_guesser_mixed", 1.0 - report["mixed_false_mastery_guesser"]),
                          ("no_false_mastery_crammer_mixed", 1.0 - report["mixed_false_mastery_crammer"]), ("true_mastery_knower_mixed", report["mixed_true_mastery_knower"])):
        _check(checks, "mastery_simulation", metric, value, floors.get(metric, 1.0), f"{report['learners']} simulated learners of each kind over {report['days']} days", n=report["learners"])
    return report


def mastery_stress_checks(checks, floors, report=None):
    """The mastery estimate under misspecification (mastery_stress.py), SYNTHETIC: simulated learners whose true guess (0.25 to 0.50) and slip (0.05 to 0.25) differ from the model's assumptions, and who learn within a session.
    Floors apply to each metric pooled over the scenarios (`overall`) and to its worst scenario (`worst`), so one scenario cannot degrade unnoticed behind a good average. The floors are set from the measurement
    (thresholds.json): they pin today's behaviour, including its weaknesses (a learner who guesses half the time is falsely mastered more often), and say nothing about real learners."""
    from . import mastery_stress

    report = report or mastery_stress.evaluate()
    note = f"SYNTHETIC; {report['learners_per_cell']} simulated learners per kind in each of {len(report['scenarios'])} guess/slip scenarios; not validation on real learners"
    names = {"interval_coverage": ("interval_coverage", False), "no_false_mastery_guesser": ("false_mastery_guesser", True), "no_false_mastery_partial": ("false_mastery_partial", True), "true_mastery_knower": ("true_mastery_knower", False)}
    for scope in ("overall", "worst"):
        for metric, (source, invert) in names.items():
            floor_name = f"{scope}_{metric}"
            if floor_name not in floors:  # no floor configured, no check: a floor is never invented
                continue
            value = report[scope][source]["value"] if scope == "overall" else report[scope][source]
            n = report["overall"][source]["n"] if scope == "overall" else report["learners_per_cell"]
            worst_name = max(report["scenarios"], key=lambda k: report["scenarios"][k][source]["value"] * (1 if invert else -1)) if scope == "worst" else "pooled"
            _check(checks, "mastery_misspecification", floor_name, 1.0 - value if invert else value, floors[floor_name], f"{note}; {scope}: {worst_name}", n=n)
    return report


def uncertainty_annotation(checks, retrieval, prerequisites, floors):
    """Adds sample sizes and intervals to the checks (backend/prereqai_eval/uncertainty.py) from the counts the reports carry; a metric whose count is not carried says so and is flagged low-power."""
    from collections import Counter

    sizes, notes = {}, {}
    if retrieval:
        per_paper = Counter(q["paper"] for q in retrieval_real_questions())
        for metric in ("hybrid_recall_at_k", "hybrid_mrr"):
            sizes[("retrieval_real", metric)] = retrieval["questions"]
        notes[("retrieval_real", "hybrid_mrr")] = notes[("retrieval_real", "blinded_hybrid_mrr")] = "a mean of per-question reciprocal ranks, which the report does not keep"
        for paper_id, count in per_paper.items():
            sizes[("retrieval_real", f"hybrid_recall:{paper_id}")] = sizes[("retrieval_real", f"hybrid_not_below_lexical:{paper_id}")] = count
        sizes[("retrieval_real", "blinded_hybrid_recall_at_k")] = 24
        sizes[("retrieval_real", "cot_holdout_hybrid_recall_at_k")] = 12
    if prerequisites:
        sizes[("prerequisites_real", "precision")] = prerequisites["tp"] + prerequisites["fp"]
        sizes[("prerequisites_real", "recall")] = prerequisites["tp"] + prerequisites["fn"]
    for check in checks:
        if check["group"] == "mastery_simulation":
            sizes[("mastery_simulation", check["metric"])] = 400
        if check["group"] == "math_real" and check["metric"] == "annotated_equations":
            for metric in ("precision", "recall", "extraction_precision", "extraction_recall"):
                sizes[("math_real", metric)] = int(check["value"])
        if check["group"] == "math_subtopics" and check["metric"] == "equations":
            sizes[("math_subtopics", "precision")] = sizes[("math_subtopics", "recall")] = int(check["value"])
    clusters = {}
    rows = ((retrieval or {}).get("systems") or {}).get("hybrid", {}).get("by_paper", {}).values()
    if rows:
        clusters[("retrieval_real", "hybrid_recall_at_k")] = [(round(r["recall_at_k"] * r["questions"]), r["questions"]) for r in rows]
    if prerequisites and prerequisites.get("papers"):
        clusters[("prerequisites_real", "precision")] = [(r["tp"], r["tp"] + r["fp"]) for r in prerequisites["papers"].values()]
        clusters[("prerequisites_real", "recall")] = [(r["tp"], r["tp"] + r["fn"]) for r in prerequisites["papers"].values()]
    return uncertainty.annotate(checks, sizes, notes, clusters)


def retrieval_real_questions():
    from . import retrieval_real

    return retrieval_real.load()["questions"]


def run_gate(thresholds=None, benchmark_manifest=None):
    """{"passed", "checks": [...], "real_papers": {...}} for the thresholds (default: thresholds.json). Never raises for a failed score: a failure is a failed check."""
    from . import benchmark
    from .harness import DEFAULT_FIXTURES, evaluate
    from .pdf_eval import evaluate_pdf

    floors = thresholds or load_thresholds()
    checks: list[Any] = []
    text = evaluate(str(DEFAULT_FIXTURES))
    group = floors["text_fixtures"]
    _check(checks, "text_fixtures", "concepts_precision", text["concepts"]["precision"], group["concepts_precision"], f"fp={text['concepts']['fp']}", n=_pr(text["concepts"], "tp", "fp"))
    _check(checks, "text_fixtures", "concepts_recall", text["concepts"]["recall"], group["concepts_recall"], f"fn={text['concepts']['fn']}", n=_pr(text["concepts"], "tp", "fn"))
    _check(checks, "text_fixtures", "prerequisites_recall", text["prerequisites"]["recall"], group["prerequisites_recall"], f"fn={text['prerequisites']['fn']}", n=_pr(text["prerequisites"], "tp", "fn"))
    _check(checks, "text_fixtures", "prerequisites_precision", text["prerequisites"]["precision"], group["prerequisites_precision"], f"fp={text['prerequisites']['fp']}", n=_pr(text["prerequisites"], "tp", "fp"))
    pdf = evaluate_pdf()
    group = floors["synthetic_pdf"]
    _check(checks, "synthetic_pdf", "headings_f1", pdf["headings"]["f1"], group["headings_f1"], "; ".join(f"{r['id']}: missed {r['headings'].get('missed', [])} spurious {r['headings'].get('spurious', [])}" for r in pdf["fixtures"] if r["ok"] and (r["headings"].get("missed") or r["headings"].get("spurious"))), n=_pr(pdf["headings"], "tp", "fp", "fn"))
    _check(checks, "synthetic_pdf", "concepts_precision", pdf["concepts"]["precision"], group["concepts_precision"], n=_pr(pdf["concepts"], "tp", "fp"))
    _check(checks, "synthetic_pdf", "concepts_recall", pdf["concepts"]["recall"], group["concepts_recall"], n=_pr(pdf["concepts"], "tp", "fn"))
    _check(checks, "synthetic_pdf", "roles_accuracy", pdf["roles"]["accuracy"], group["roles_accuracy"], n=pdf["roles"]["total"])
    _check(checks, "synthetic_pdf", "coverage_recall", pdf["coverage"]["recall"], group["coverage_recall"], n=_pr(pdf["coverage"], "tp", "fn"))
    _check(checks, "synthetic_pdf", "coverage_f1", pdf["coverage"]["f1"], group["coverage_f1"], n=_pr(pdf["coverage"], "tp", "fp", "fn"))
    _check(checks, "synthetic_pdf", "pipeline_success", pdf["pipeline"]["succeeded"] / max(1, pdf["pipeline"]["total"]), group["pipeline_success"], n=pdf["pipeline"]["total"])
    evidence = evidence_scores()
    group = floors["synthetic_evidence"]
    for metric in ("concept_coverage", "exact_quotation", "residue_free", "mentions_concept", "page_known"):
        _check(checks, "synthetic_evidence", metric, evidence[metric], group[metric], f"missing: {evidence['missing']}" if metric == "concept_coverage" and evidence["missing"] else "", n=evidence["concepts"] if metric == "concept_coverage" else evidence["passages"])
    real = benchmark.evaluate_benchmark(benchmark_manifest or benchmark.DEFAULT_MANIFEST)
    group = floors["real_papers_provisional"]
    _check(checks, "real_papers_provisional", "evaluated_papers", real["counts"]["evaluated"], group["evaluated_papers"], "a paper drops out when its licence, PDF hash or approved annotation is lost")
    if real["counts"]["evaluated"]:
        worst = lambda key, field: "; ".join(f"{r['id']}: {field} {r[key][field]}" for r in real["papers"] if r["ok"] and r[key][field])
        _check(checks, "real_papers_provisional", "headings_f1", real["headings"]["f1"], group["headings_f1"], worst("headings", "missed") + (" | spurious " + worst("headings", "spurious") if worst("headings", "spurious") else ""), n=_pr(real["headings"], "tp", "fp", "fn"))
        _check(checks, "real_papers_provisional", "headings_precision", real["headings"]["precision"], group["headings_precision"], "spurious headings: " + worst("headings", "spurious"), n=_pr(real["headings"], "tp", "fp"))
        _check(checks, "real_papers_provisional", "concepts_precision", real["concepts"]["precision"], group["concepts_precision"], "false positives: " + worst("concepts", "spurious"), n=_pr(real["concepts"], "tp", "fp"))
        _check(checks, "real_papers_provisional", "concepts_recall", real["concepts"]["recall"], group["concepts_recall"], "false negatives: " + worst("concepts", "missed"), n=_pr(real["concepts"], "tp", "fn"))
        _check(checks, "real_papers_provisional", "roles_accuracy", real["roles"]["accuracy"], group["roles_accuracy"], "wrong roles: " + worst("roles", "wrong"), n=real["roles"]["total"])
    held = heldout_checks(checks, floors.get("heldout_invariants", {}))
    retrieval_checks(checks)
    negative_control_checks(checks, floors.get("negative_controls", {}))
    caption_checks(checks, floors.get("captions", {}))
    graph_checks(checks, floors.get("prerequisite_graph", {}))
    mastery_sim_checks(checks, floors.get("mastery_simulation", {}))
    stress = mastery_stress_checks(checks, floors.get("mastery_misspecification", {}))
    claim_grounding_checks(checks, floors.get("claim_grounding", {}))
    claim_grounding_heldout_checks(checks, floors.get("claim_grounding_heldout", {}))
    claim_verdict_checks(checks, floors.get("claim_verdicts", {}))
    misconception_reach_checks(checks, floors.get("misconception_reach", {}))
    domain_control_checks(checks, floors.get("domain_controls", {}))
    fixture_lock_checks(checks)
    math_checks(checks, floors.get("math_subtopics", {}))
    measured = real_retrieval_checks(checks, floors.get("retrieval_real", {}))
    answers = answer_grounding_checks(checks, floors.get("answer_grounding", {}))
    real_math_checks(checks, floors.get("math_real", {}))
    prerequisites = real_prerequisite_checks(checks, floors.get("prerequisites_real", {}))
    uncertain = uncertainty_annotation(checks, measured, prerequisites, floors)
    from . import review, reviewed_eval

    return {"passed": all(c["passed"] for c in checks), "mastery_misspecification": stress, "label_review": review.summary_all(), "human_reviewed": reviewed_eval.report(), "checks": checks, "uncertainty": {"low_power": [list(item) for item in uncertain], "validity": uncertainty.VALIDITY}, "retrieval_real": measured, "answer_grounding": answers, "prerequisites_real": prerequisites, "heldout": held and {"papers": [{k: row[k] for k in ("id", "arxiv_id", "licence", "licence_checked_by", "sha256", "ok")} for row in held["papers"]]},
            "real_papers": {"status": real["status"], "per_paper": [{"id": r["id"], "review_kind": r.get("review_kind"), "headings_f1": r["headings"]["f1"], "concepts_f1": r["concepts"]["f1"]}
                                                                  for r in real["papers"] if r["ok"]],
                            "aggregate": {key: real.get(key) for key in ("headings", "concepts", "coverage", "roles")},
                            "human_reviewed": real.get("human_reviewed"), "provisional": real.get("provisional")}}


def failed_checks(report):
    """[(group, metric, value, threshold)] of every check the report failed, in report order: what an assertion on a gate report prints, so a failure names its cause."""
    return [(c["group"], c["metric"], c["value"], c["threshold"]) for c in report.get("checks", []) if not c["passed"]]


def render_gate(report):
    lines = ["REGRESSION GATE: " + ("PASSED" if report["passed"] else "FAILED")]
    for check in report["checks"]:
        lines.append(f"  [{'ok' if check['passed'] else 'FAIL'}] {check['group']:<24}{check['metric']:<24}{check['value']:.3f} (floor {check['threshold']})")
        if not check["passed"] and check["detail"]:
            lines.append(f"        what to look at: {check['detail']}")
    lines.extend(uncertainty.render(report["checks"]))
    if report.get("label_review"):
        from . import review

        lines.extend(review.render(report["label_review"]))
        from . import reviewed_eval

        lines.extend(reviewed_eval.render(report["human_reviewed"]))
    for paper in (report.get("heldout") or {}).get("papers", []):
        lines.append(f"held-out {paper['id']:<18} arXiv {paper['arxiv_id']} {paper['licence']} sha256 {paper['sha256'][:12]}: licence read by {paper['licence_checked_by'].split(',')[0]} (not a human reviewer)")
    measured = report.get("retrieval_real")
    if measured:
        lexical, hybrid = measured["systems"]["lexical"], measured["systems"]["hybrid"]
        lines.append(f"retrieval on real papers ({measured['questions']} AI-written, unreviewed questions, no absolute floor held): recall@{measured['k']} lexical {lexical['recall_at_k']:.3f}, hybrid {hybrid['recall_at_k']:.3f}; "
                     f"MRR lexical {lexical['mrr']:.3f}, hybrid {hybrid['mrr']:.3f}; gold phrase in extracted text {measured['gold_in_text']:.3f}")
        for paper_id in measured["papers"]:
            lines.append(f"  {paper_id:<18} lexical recall {lexical['by_paper'][paper_id]['recall_at_k']:.2f} MRR {lexical['by_paper'][paper_id]['mrr']:.2f}; hybrid recall {hybrid['by_paper'][paper_id]['recall_at_k']:.2f} MRR {hybrid['by_paper'][paper_id]['mrr']:.2f}")
    real = report["real_papers"]
    lines.append(f"real papers: {real['status'].upper()} " + ("(annotations approved by an AI, not a human reviewer: the floors above guard against regressions but are not validated ground truth)"
                 if real["status"] == "provisional" else "(human-reviewed annotations)" if real["status"] == "human_reviewed" else "(no scored paper)"))
    for paper in real["per_paper"]:
        lines.append(f"  {paper['id']:<18} approved by {paper['review_kind']}: headings F1 {paper['headings_f1']:.2f}, concepts F1 {paper['concepts_f1']:.2f}")
    if not report["passed"]:
        lines.append("A floor was missed: find what changed (git diff, then the named false positives and negatives above), fix the pipeline, or, if the change is intended, say why and lower the floor in thresholds.json.")
    return "\n".join(lines)
