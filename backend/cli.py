"""PreReqAI command-line entrypoint.

The repository had no CLI before this: no argument-parsing framework is
declared anywhere in requirements.txt, and no `__main__`/console_scripts
entrypoint existed. This adds one using only Python's standard-library
argparse (no new dependency, nothing that could compete with a CLI
framework that isn't there), following the one convention the codebase
does already establish everywhere else in this package: every public
result already has a deterministic to_dict() (see AgentTaskRecoveryExecutionDecisionLifecycleResult,
models.py) -- `--json` reuses that verbatim as this CLI's machine-readable
mode, rather than inventing a second, competing shape.

Usage:
    python -m backend.cli recovery-decision evaluate <task-id> [--json]
"""

import argparse
import json
import contextlib
import os
import sys

from backend.python_version import check_python_version

check_python_version()  # before the heavy imports below, which fail obscurely on an old interpreter

from backend.generation_cli_parser import add_api_generation_parser
from backend.version import __version__
from backend.cli_common import EXIT_FAILURE, EXIT_OK, EXIT_USAGE  # noqa: F401
from backend.cli_tour import offer_tour, run_tour
from backend.cli_prerequisites import (
    add_prerequisites_parser,
    run_prerequisites_analyze,
    run_prerequisites_ask,
    run_prerequisites_candidates,
    run_prerequisites_custom_concept,
    run_prerequisites_profile,
    run_prerequisites_curriculum,
    run_prerequisites_evidence,
    run_prerequisites_readings,
    run_prerequisites_review,
)


# The recovery-decision names below pull in ~250 modules (about 0.2s of start-up); the `prerequisites` and API-generation
# commands never need them, so they load on first use. They stay importable from backend.cli (module __getattr__).
_LAZY_SOURCES = {
    # the api-generation commands (generator, drafts, LLM package) load when one of them runs; their parser does not
    "backend.cli_api_generation": (
        "EXIT_GENERATION_FAILED", "EXIT_INTERNAL_ERROR", "EXIT_INVALID_INPUT", "_generation_exit_code", "_load_draft",
        "_run_api_generation_check", "_run_api_generation_generate", "run_api_generation_check", "run_api_generation_generate",
    ),
    "backend.agent_task_recovery_execution_precondition_snapshots": (
        "HEALTH_HEALTHY", "IMPACT_LIFECYCLE_CLEAN", "IMPACT_LIFECYCLE_REMEDIATED", "IMPACT_LIFECYCLE_UP_TO_DATE",
        "LIFECYCLE_VERIFICATION_VALID", "READY",
        "InvalidAgentTaskRecoveryExecutionDecisionLifecycleFacadeError",
        "InvalidAgentTaskRecoveryExecutionDecisionLifecycleHealthError",
        "InvalidAgentTaskRecoveryExecutionDecisionLifecycleReadinessError",
    ),
    "backend.recovery_decision_services": (
        "_build_collaborators", "_build_health_stack", "build_recovery_decision_facade",
        "build_recovery_decision_health_and_readiness_services", "build_recovery_decision_health_service",
        "build_recovery_decision_readiness_service",
    ),
}
_LAZY_MODULE = {name: module for module, names in _LAZY_SOURCES.items() for name in names}


def __getattr__(name):
    module = _LAZY_MODULE.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import importlib

    value = getattr(importlib.import_module(module), name)
    globals()[name] = value
    return value


def _lazy(name):
    """A recovery-decision name, loaded on first use; read from this module so a test that replaces it still takes effect."""
    return globals()[name] if name in globals() else __getattr__(name)




def _is_success(result) -> bool:
    """A lifecycle counts as successful only when its own status is one
    of the non-blocking outcomes, verification agrees, and nothing is
    still reported blocking -- the same three signals a caller would
    otherwise have to check by hand across three separate result
    objects."""
    return (
        result.overall_status in (_lazy("IMPACT_LIFECYCLE_REMEDIATED"), _lazy("IMPACT_LIFECYCLE_CLEAN"), _lazy("IMPACT_LIFECYCLE_UP_TO_DATE"))
        and result.verification_status == _lazy("LIFECYCLE_VERIFICATION_VALID")
        and not result.blocking_conditions
    )


def _report_unexpected_failure(verb, error) -> int:
    """One message for an unexpected recovery-decision failure, matching the
    HTTP API's wording ("Failed to <verb> the recovery execution decision
    lifecycle") with the underlying reason and a next step."""
    print(f"error: failed to {verb} the recovery execution decision lifecycle: {type(error).__name__}: {error}",
          file=sys.stderr)
    print("  hint: run `recovery-decision readiness` to check configuration and dependencies", file=sys.stderr)
    return EXIT_FAILURE


def _format_human(result) -> str:
    lines = [
        f"authoritative decision: {result.authoritative_decision_id}",
        f"lineage status: {result.decision_lineage_status}",
        "affected artifacts: " + (", ".join(result.affected_artifacts) if result.affected_artifacts else "none"),
        f"remediation operation id: {result.remediation_operation_id}",
        f"reconciliation operation id: {result.reconciliation_operation_id}",
        "blockers: " + (", ".join(result.blocking_conditions) if result.blocking_conditions else "none"),
        f"verification status: {result.verification_status}",
        f"overall status: {result.overall_status}",
    ]
    return "\n".join(lines)


def _format_health_human(result) -> str:
    lines = [
        f"overall status: {result.status}",
        f"authoritative decision: {result.authoritative_decision_id}",
        f"latest lifecycle result: {result.latest_lifecycle_result_id}",
        "dependencies:",
    ]
    for dependency in result.dependency_diagnostics:
        reason = dependency.failure_reason if dependency.failure_reason is not None else "none"
        lines.append(
            f"  - {dependency.dependency}: {dependency.status} "
            f"(blocking={dependency.blocking}) reason={reason} last_verified={dependency.last_verified_state}"
        )
    return "\n".join(lines)


def _format_readiness_human(result) -> str:
    lines = [
        f"status: {result.status}",
        f"configuration status: {result.configuration_status}",
        f"dependency status: {result.dependency_status}",
        f"decision lineage status: {result.decision_lineage_status}",
        f"verification status: {result.verification_status}",
        "blocking conditions: " + (", ".join(result.blocking_conditions) if result.blocking_conditions else "none"),
        "issues: " + ("; ".join(result.issues) if result.issues else "none"),
    ]
    return "\n".join(lines)


def _add_recovery_decision_parser(subparsers):
    recovery_decision = subparsers.add_parser(
        "recovery-decision", help="Recovery execution decision lifecycle operations: evaluate, diagnose, readiness",
    )
    recovery_decision_subparsers = recovery_decision.add_subparsers(dest="recovery_decision_command", required=True)

    evaluate = recovery_decision_subparsers.add_parser(
        "evaluate",
        help="Evaluate a task's recovery execution decision lifecycle end to end",
        epilog="Exit codes: 0 lifecycle remediated, clean or up to date and verified; 1 blocked, unverified or failed; 2 usage error.",
    )
    evaluate.add_argument("task_id", help="The task id to evaluate")
    evaluate.add_argument(
        "--json", action="store_true", dest="as_json",
        help="Print the machine-readable result contract (AgentTaskRecoveryExecutionDecisionLifecycleResult.to_dict()) as JSON",
    )

    diagnose = recovery_decision_subparsers.add_parser(
        "diagnose",
        help=(
            "Diagnostic-only: report the health of a task's recovery execution decision "
            "lifecycle and its dependencies, without evaluating or changing anything"
        ),
        epilog="Exit codes: 0 healthy; 1 degraded, blocked, unavailable or failed; 2 usage error.",
    )
    diagnose.add_argument("task_id", help="The task id to diagnose")
    diagnose.add_argument(
        "--json", action="store_true", dest="as_json",
        help="Print the machine-readable result contract (AgentTaskRecoveryExecutionDecisionLifecycleHealthResult.to_dict()) as JSON",
    )

    readiness = recovery_decision_subparsers.add_parser(
        "readiness",
        help=(
            "Deploy/CI readiness gate: composes configuration validation, dependency "
            "diagnostics, and (if a task id is given) that task's lifecycle health into "
            "one ready/blocked verdict. Diagnostic-only -- never evaluates or changes anything"
        ),
        epilog="Exit codes: 0 ready; 1 blocked or failed; 2 usage error.",
    )
    readiness.add_argument("task_id", nargs="?", default=None, help="Optional task id to include in the readiness check")
    readiness.add_argument(
        "--json", action="store_true", dest="as_json",
        help="Print the machine-readable result contract (AgentTaskRecoveryExecutionDecisionLifecycleReadinessResult.to_dict()) as JSON",
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        # The real invocation: there is no installed `prereqai` console script (no package metadata
        # declares one), so usage and error lines name the command a user can actually run.
        prog="python -m backend.cli",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="PreReqAI command-line interface. Run it from the repository root.",
        epilog=(
            "Examples:\n"
            "  python -m backend.cli prerequisites analyze paper.pdf\n"
            "  python -m backend.cli api-generation generate --draft examples/api-generation/draft.json \\\n"
            "      --output-dir ./out --dry-run\n"
            "  python -m backend.cli recovery-decision readiness --json\n"
            "\n"
            "Run `python -m backend.cli <command> --help` for a command's subcommands, and\n"
            "`python -m backend.cli <command> <subcommand> --help` for its arguments and exit codes."
        ),
    )
    parser.add_argument("--version", action="version", version=f"PreReqAI {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True, metavar="<command>")
    add_prerequisites_parser(subparsers)
    add_api_generation_parser(subparsers)
    _add_recovery_decision_parser(subparsers)
    return parser


def _run_recovery_decision_evaluate(args, facade) -> int:
    facade = facade if facade is not None else _lazy("build_recovery_decision_facade")()
    try:
        result = facade.evaluate(args.task_id)
    except _lazy("InvalidAgentTaskRecoveryExecutionDecisionLifecycleFacadeError") as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILURE
    except Exception as error:  # never leak a composed service's internals as a stack trace by default
        return _report_unexpected_failure("evaluate", error)

    if args.as_json:
        print(json.dumps(result.to_dict(), indent=2, default=str, sort_keys=True))
    else:
        print(_format_human(result))

    return EXIT_OK if _is_success(result) else EXIT_FAILURE


def _run_recovery_decision_diagnose(args, health_service) -> int:
    """Diagnostic-only: calls LLMAgentTaskRecoveryExecutionDecisionLifecycle
    HealthService.check() (#6, which itself composes #7's per-dependency
    diagnostics) -- never facade.evaluate(), so this command can never
    execute remediation/recovery or change any persisted state."""
    health_service = health_service if health_service is not None else _lazy("build_recovery_decision_health_service")()
    try:
        result = health_service.check(args.task_id)
    except _lazy("InvalidAgentTaskRecoveryExecutionDecisionLifecycleHealthError") as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILURE
    except Exception as error:  # never leak a composed service's internals as a stack trace by default
        return _report_unexpected_failure("diagnose", error)

    if args.as_json:
        print(json.dumps(result.to_dict(), indent=2, default=str, sort_keys=True))
    else:
        print(_format_health_human(result))

    # Same non-success diagnostic convention as `evaluate`: only a clean
    # HEALTH_HEALTHY verdict is EXIT_OK; degraded/blocked/unavailable are
    # all EXIT_FAILURE -- there is no third exit code family to invent.
    return EXIT_OK if result.status == _lazy("HEALTH_HEALTHY") else EXIT_FAILURE


def _run_recovery_decision_readiness(args, readiness_service) -> int:
    """Diagnostic-only: calls LLMAgentTaskRecoveryExecutionDecisionLifecycle
    ReadinessService.check() (#13, which itself composes #12's
    configuration validator and #6/#7's health/dependency diagnostics) --
    never facade.evaluate() and never lifecycle_service.run()/
    reconciliation_service.reconcile(), so this command can never execute
    remediation/recovery or change any persisted state."""
    readiness_service = readiness_service if readiness_service is not None else _lazy("build_recovery_decision_readiness_service")()
    try:
        result = readiness_service.check(args.task_id)
    except _lazy("InvalidAgentTaskRecoveryExecutionDecisionLifecycleReadinessError") as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILURE
    except Exception as error:  # never leak a composed service's internals as a stack trace by default
        return _report_unexpected_failure("compute readiness for", error)

    if args.as_json:
        print(json.dumps(result.to_dict(), indent=2, default=str, sort_keys=True))
    else:
        print(_format_readiness_human(result))

    # Same non-success diagnostic convention as `evaluate`/`diagnose`:
    # only READY is EXIT_OK; BLOCKED is EXIT_FAILURE.
    return EXIT_OK if result.status == _lazy("READY") else EXIT_FAILURE


def main(argv=None, facade=None, health_service=None, readiness_service=None) -> int:
    """Entry point. `facade`/`health_service`/`readiness_service`, when
    given, replace build_recovery_decision_facade()/
    build_recovery_decision_health_service()/
    build_recovery_decision_readiness_service() -- used by tests to
    exercise CLI parsing/formatting/exit-code behavior against a known
    result without re-deriving the full service wiring, the same
    fixture-reuse approach this package's own test suites already use."""
    parser = _build_parser()
    given = list(sys.argv[1:] if argv is None else argv)
    if not given:  # a first try with no command: show the help (with "start here" and examples), not just an error
        try:
            with contextlib.redirect_stdout(sys.stderr):
                parser.parse_args(["--help"])
        except SystemExit:
            pass
        return EXIT_USAGE
    args = parser.parse_args(argv)

    if args.command == "recovery-decision" and args.recovery_decision_command == "evaluate":
        return _run_recovery_decision_evaluate(args, facade)
    if args.command == "recovery-decision" and args.recovery_decision_command == "diagnose":
        return _run_recovery_decision_diagnose(args, health_service)
    if args.command == "recovery-decision" and args.recovery_decision_command == "readiness":
        return _run_recovery_decision_readiness(args, readiness_service)

    if args.command == "api-generation" and args.api_generation_command == "generate":
        return _lazy("run_api_generation_generate")(args)
    if args.command == "api-generation" and args.api_generation_command == "check":
        return _lazy("run_api_generation_check")(args)

    if args.command == "prerequisites" and args.prerequisites_command == "tour":
        return run_tour()
    if args.command == "prerequisites" and args.prerequisites_command in ("analyze", "ask"):
        offer_tour(args.as_json)
    if args.command == "prerequisites" and args.prerequisites_command == "analyze":
        return run_prerequisites_analyze(args)
    if args.command == "prerequisites" and args.prerequisites_command == "ask":
        return run_prerequisites_ask(args)
    if args.command == "prerequisites" and args.prerequisites_command == "profile":
        return run_prerequisites_profile(args)
    if args.command == "prerequisites" and args.prerequisites_command in ("readings", "evidence", "curriculum"):
        return {"readings": run_prerequisites_readings, "evidence": run_prerequisites_evidence, "curriculum": run_prerequisites_curriculum}[args.prerequisites_command](args)
    if args.command == "prerequisites" and args.prerequisites_command in ("candidates", "custom-concept"):
        return {"candidates": run_prerequisites_candidates, "custom-concept": run_prerequisites_custom_concept}[args.prerequisites_command](args)
    if args.command == "prerequisites" and args.prerequisites_command == "review":
        return run_prerequisites_review(args)

    parser.print_usage(sys.stderr)
    return EXIT_USAGE


def _tolerate_unencodable_output() -> None:
    """A paper title or concept outside the console's code page (cp1252 on a Windows console, ASCII under a C locale or a
    redirect) must print as an escape like \\u2207, not crash the command with a UnicodeEncodeError after the analysis ran."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(errors="backslashreplace")


def _main_quietly() -> int:
    """`... | head` or quitting `less` closes our stdout early: stop quietly instead of a BrokenPipeError traceback."""
    _tolerate_unencodable_output()
    try:
        code = main()
        sys.stdout.flush()
        return code
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())  # so interpreter shutdown does not flush into the dead pipe
        return 141  # 128 + SIGPIPE, what a shell reports for a command stopped this way


if __name__ == "__main__":
    sys.exit(_main_quietly())
