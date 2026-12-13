"""python -m backend.prereqai_eval [--pdf | --benchmark [--manifest FILE] | --approve FILE --reviewer NAME | --fixtures FILE] [--json]"""
from typing import Any
import argparse
import json
from pathlib import Path
import sys

from .harness import DEFAULT_FIXTURES, AnnotationError, evaluate, render


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m backend.prereqai_eval", description="Score concept and prerequisite detection on labelled fixtures.")
    parser.add_argument("--fixtures", default=str(DEFAULT_FIXTURES), help="annotation file (default: the bundled fixtures)")
    parser.add_argument("--pdf", action="store_true", help="evaluate generated synthetic academic PDFs through the full pipeline (needs PyMuPDF)")
    parser.add_argument("--benchmark", action="store_true", help="evaluate the real-paper benchmark (reviewed annotations only; needs PyMuPDF; reported apart from --pdf)")
    parser.add_argument("--performance", action="store_true", help="time the pipeline stage by stage on a generated PDF (see --pages); machine-dependent, for comparing changes")
    parser.add_argument("--pages", type=int, default=120, help="pages of the --performance PDF (at least 100; default 120)")
    parser.add_argument("--manifest", default=None, help="benchmark manifest (default: the bundled one)")
    parser.add_argument("--approve", metavar="ANNOTATION", default=None, help="record a person's approval of a benchmark annotation (needs --reviewer)")
    parser.add_argument("--reviewer", default=None, help="the name of the person approving the annotation")
    parser.add_argument("--reviewer-kind", choices=("human", "ai"), default="human", help="who is approving (default human): an AI's approval is recorded as such and keeps the scores provisional")
    parser.add_argument("--review-export", metavar="LABEL_SET", default=None, help="write a blind review sheet of a label set (prerequisites, retrieval, claims, candidates, equations) to --review-out")
    parser.add_argument("--priority", type=int, default=None, metavar="N", help="with --review-export: only the N items whose label a person should settle first (a review priority, not a correctness score)")
    parser.add_argument("--flags", action="append", default=[], help="with --priority: a learner's question_flags.json whose reports raise a quiz question's priority, repeatable")
    parser.add_argument("--review-packet", type=int, metavar="N", default=None, help="write a blinded, stratified review packet of N items per label set (the same items for both reviewers) to the directory --review-out; prints the sample report")
    parser.add_argument("--packet-seed", default="prereqai", help="with --review-packet: the sampling seed (the same seed and labels give the same packet)")
    parser.add_argument("--packet-progress", metavar="PACKET", default=None, help="per label set: how many packet items have no, one or two human decisions (counted from the review store)")
    parser.add_argument("--review-out", default=None, help="the file --review-export writes (default: stdout)")
    parser.add_argument("--reveal-ai", action="store_true", help="with --review-export: include the AI's label (the sheet is then not blind)")
    parser.add_argument("--issue-key", metavar="NAME", default=None, help="issue the reviewer key a human reviewer needs (shown once; only its hash is stored); one key per reviewer name")
    parser.add_argument("--review-import", metavar="SHEET", default=None, help="record the decisions of a filled-in review sheet (its reviewer block names who and what kind)")
    parser.add_argument("--review-status", nargs="?", const="all", default=None, metavar="LABEL_SET", help="human-reviewed, disputed and provisional counts, kappa and disagreements (default: every label set)")
    parser.add_argument("--gate", action="store_true", help="the regression gate: synthetic gold fixtures and the provisional real-paper floors against thresholds.json; exit code 1 on a regression")
    parser.add_argument("--heldout", action="store_true", help="the held-out PDF invariants (GQA, Mistral 7B, Constitutional AI): references, headings, concepts and evidence quotations; part of --gate")
    parser.add_argument("--status", action="store_true", help="list, for every benchmark paper, everything still missing before it can be scored")
    parser.add_argument("--register", metavar="PDF", default=None, help="add a PDF you have the right to redistribute to the benchmark (needs --id, --licence, --licence-evidence, --licence-checked-by)")
    parser.add_argument("--id", default=None, help="the paper's benchmark id (with --register)")
    parser.add_argument("--licence", default=None, help="the SPDX licence of the paper, such as CC-BY-4.0 (with --register)")
    parser.add_argument("--licence-evidence", default=None, help="the link where the licence is stated (with --register)")
    parser.add_argument("--licence-checked-by", default=None, help="the name of the person who read that licence (with --register)")
    for flag in ("title", "source-url", "venue", "year"):
        parser.add_argument(f"--{flag}", default=None, help=f"the paper's {flag.replace('-', ' ')}, for an id the manifest does not list yet (with --register)")
    parser.add_argument("--author", action="append", default=[], help="an author, repeatable (with --register, for a new id)")
    parser.add_argument("--calibration", action="store_true", help="how well the mastery estimate predicts answers: replays the exported profiles named with --profile (default: simulated learners, which checks the harness only)")
    parser.add_argument("--item-analysis", action="store_true", help="difficulty, discrimination, unchosen options and possible miskeys of the practice questions from the exported profiles named with --profile")
    parser.add_argument("--predictive", action="store_true", help="predict each answer from the earlier ones only and score it (log-loss, Brier, reliability); --log FILE names attempt logs, default a simulated log")
    parser.add_argument("--stress", action="store_true", help="the SYNTHETIC misspecification stress test of the mastery estimate (true guess 0.25-0.50, slip 0.05-0.25, within-session learning): interval coverage, false and true mastery per scenario; add --json for the full report")
    parser.add_argument("--export-log", action="store_true", help="write an attempt log (prereqai-attempt-log v1) from the exported learner profiles named with --profile, to --out (default: stdout); learner names become keyed pseudonyms under a random per-export salt unless --salt is given (pseudonymised, NOT anonymous)")
    parser.add_argument("--salt", default=None, help="with --export-log: a salt of your choosing, for reproducible pseudonyms; keep it apart from the file")
    parser.add_argument("--provenance", default="unknown", choices=["real", "synthetic", "unknown"], help="with --export-log: what the answers are (default unknown); real needs --provenance-evidence")
    parser.add_argument("--provenance-evidence", default="", help="with --export-log --provenance real: how the answers were collected (consent, source), recorded in the file")
    parser.add_argument("--consent-statement", default="", help="with --export-log --provenance real: what the learners agreed to (recorded in the file)")
    parser.add_argument("--consent-date", default="", help="with --export-log --provenance real: the date that consent was recorded, YYYY-MM-DD")
    parser.add_argument("--out", default=None, help="with --export-log: the file to write")
    parser.add_argument("--log", action="append", default=[], help="an attempt log (JSON) for --predictive, repeatable")
    parser.add_argument("--profile", action="append", default=[], help="an exported learner profile (JSON) for --calibration, repeatable")
    parser.add_argument("--json", action="store_true", help="print the full report as JSON")
    args = parser.parse_args(argv)
    if args.stress:
        from . import mastery_stress

        report = mastery_stress.evaluate()
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            print(f"{report['note']}\n" + "\n".join(f"{key}: coverage {row['interval_coverage']['value']} false mastery guesser {row['false_mastery_guesser']['value']} partial {row['false_mastery_partial']['value']} true mastery {row['true_mastery_knower']['value']}" for key, row in report["scenarios"].items())
                  + f"\nworst {report['worst']}\noverall " + ", ".join(f"{k} {v['value']} [{v['low']}, {v['high']}]" for k, v in report["overall"].items()))
        return 0
    if args.export_log:
        from . import predictive

        if not args.profile:
            print("--export-log needs at least one --profile FILE", file=sys.stderr)
            return 2
        if args.provenance == "real" and not args.provenance_evidence.strip():
            print("--provenance real needs --provenance-evidence saying how the answers were collected", file=sys.stderr)
            return 2
        consent = {"statement": args.consent_statement, "recorded_on": args.consent_date}
        if args.provenance == "real":
            try:
                predictive.consent_record(args.consent_statement, args.consent_date)
            except predictive.LogError as error:
                print(f"--provenance real needs a recorded consent: {error} (--consent-statement, --consent-date)", file=sys.stderr)
                return 2
        document = predictive.export_profiles(args.profile, args.provenance, args.provenance_evidence, args.salt, consent)
        if not document["events"]:
            imported = document["export"].get("excluded_imported_questions")
            print(f"every assessed answer in the given profiles was imported ({imported} question(s)), so none can be exported as real; nothing was exported" if imported
                  else "no assessed answers were found in the given profiles; nothing was exported", file=sys.stderr)
            return 1
        text = json.dumps(document, indent=1)
        if args.out:
            Path(args.out).write_text(text + "\n", encoding="utf-8")
            print(f"wrote {len(document['events'])} events to {args.out}; pseudonymised, NOT anonymous: treat the file as personal data", file=sys.stderr)
        else:
            print(text)
        return 0
    if args.predictive:
        from . import predictive

        try:
            logs = [json.loads(Path(path).read_text(encoding="utf-8")) for path in args.log] or [predictive.simulate()]
            report = predictive.evaluate(predictive.merge(logs))
        except (OSError, ValueError) as error:  # LogError is a ValueError
            print(f"cannot evaluate: {error}", file=sys.stderr)
            return 2
        print(json.dumps(report, indent=2) if args.json else predictive.render(report))
        return 0
    if args.item_analysis:
        from . import item_analysis

        report = item_analysis.analyse(item_analysis.load(args.profile))
        print(json.dumps(report, indent=2) if args.json else item_analysis.render(report))
        return 0
    if args.calibration:
        from . import calibration

        real = calibration.load_profiles(args.profile) if args.profile else []
        report = calibration.evaluate(real or calibration.simulate(), "real" if real else "simulated",
                                      {"guess x2": calibration.Params(guess_scale=2.0), "slip x3": calibration.Params(slip_scale=3.0), "no learning": calibration.Params(learn=0.0)})
        print(json.dumps(report, indent=2) if args.json else calibration.render(report))
        return 0
    if args.review_packet or args.packet_progress:
        from . import review, review_packet

        try:
            if args.review_packet:
                packet = review_packet.build(args.review_packet, args.packet_seed)
                folder = Path(args.review_out or "review-packet")
                folder.mkdir(parents=True, exist_ok=True)
                (folder / "packet.json").write_text(json.dumps(packet, indent=1) + "\n", encoding="utf-8")
                for name, sheet in review_packet.sheets(packet).items():
                    (folder / f"sheet-{name}.json").write_text(json.dumps(sheet, indent=1) + "\n", encoding="utf-8")
                print(json.dumps(review_packet.report(packet), indent=1))
            else:
                print(json.dumps(review_packet.progress(json.loads(Path(args.packet_progress).read_text(encoding="utf-8"))), indent=1))
            return 0
        except (review.ReviewError, ValueError, OSError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
    if args.issue_key or args.review_export or args.review_import or args.review_status:
        from . import review

        try:
            if args.issue_key:
                print(f"reviewer key for {args.issue_key} (shown once, keep it private): {review.issue_key(args.issue_key)}")
                return 0
            if args.review_export:
                flags: dict[str, Any] = {}
                for path in args.flags:
                    for entry in json.loads(Path(path).read_text(encoding="utf-8")).get("flags", []):
                        flags[entry.get("question_id")] = flags.get(entry.get("question_id"), 0) + 1
                text = json.dumps(review.export_sheet(args.review_export, reveal_ai=args.reveal_ai, priority=args.priority, flags=flags), indent=1)
                if args.review_out:
                    Path(args.review_out).write_text(text + "\n", encoding="utf-8")
                else:
                    print(text)
                return 0
            if args.review_import:
                raw = Path(args.review_import).read_bytes()
                print(f"recorded {review.import_sheet(json.loads(raw), raw=raw)} decisions")
                return 0
            reports = review.summary_all() if args.review_status == "all" else {args.review_status: review.summarize(args.review_status)}
            print(json.dumps(reports, indent=2) if args.json else "\n".join(review.render(reports)))
            return 0
        except (review.ReviewError, ValueError, OSError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
    if args.gate:
        from . import gate

        report = gate.run_gate()
        print(json.dumps(report, indent=2) if args.json else gate.render_gate(report))
        return 0 if report["passed"] else 1
    if args.heldout:
        from . import heldout

        try:
            report = heldout.run_heldout()
        except heldout.HeldoutError as error:
            print("error: " + "\n       ".join(error.problems), file=sys.stderr)
            return 2
        print(json.dumps(report, indent=2) if args.json else heldout.render_heldout(report))
        return 0 if report["passed"] else 1
    if args.performance:
        from . import performance

        if args.pages < 100:
            print("error: --pages must be at least 100", file=sys.stderr)
            return 2
        report = performance.run_benchmark(args.pages)
        print(json.dumps(report, indent=2) if args.json else performance.render_performance(report))
        return 0
    if args.status or args.register:
        from . import benchmark

        manifest = args.manifest or benchmark.DEFAULT_MANIFEST
        try:
            if args.register:
                entry = benchmark.register_paper(manifest, args.register, args.id, args.licence, args.licence_evidence, args.licence_checked_by,
                                                 {"title": args.title, "authors": args.author, "source_url": args.source_url, "venue": args.venue, "year": args.year})
                print(f"{entry['id']}: PDF and licence recorded (sha256 {entry['pdf']['sha256'][:12]}...). Its annotation is pending_review: annotate it from the paper, then a person runs --approve.")
                return 0
            rows = benchmark.status(manifest)
        except benchmark.BenchmarkError as error:
            print("error: " + "\n       ".join(error.problems), file=sys.stderr)
            return 2
        print(json.dumps(rows, indent=2) if args.json else benchmark.render_status(rows))
        return 0
    if args.approve or args.benchmark:
        from . import benchmark

        try:
            if args.approve:
                benchmark.approve(args.approve, args.reviewer, kind=args.reviewer_kind)
                print(f"{args.approve}: approved by {args.reviewer.strip()}")
                return 0
            report = benchmark.evaluate_benchmark(args.manifest or benchmark.DEFAULT_MANIFEST)
        except benchmark.BenchmarkError as error:
            print("error: " + "\n       ".join(error.problems), file=sys.stderr)
            return 2
        except benchmark.check_dependencies.__globals__["PdfDependencyError"] as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        print(json.dumps(report, indent=2) if args.json else benchmark.render_benchmark(report))
        return 0
    if args.pdf:
        from .pdf_eval import PdfDependencyError, evaluate_pdf, render_pdf

        if args.fixtures != str(DEFAULT_FIXTURES):
            print("error: --pdf evaluates the bundled PDF fixtures; it cannot be combined with --fixtures", file=sys.stderr)
            return 2
        try:
            report = evaluate_pdf()
        except PdfDependencyError as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        print(json.dumps(report, indent=2) if args.json else render_pdf(report))
        return 0
    try:
        report = evaluate(args.fixtures)
    except AnnotationError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2) if args.json else render(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
