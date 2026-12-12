"""Deterministic test shards for CI: every test FILE belongs to exactly one of N shards, chosen by longest-processing-time-first on recorded per-file durations (backend/tests/shard_weights.json).

Whole files stay together, as `--dist loadfile` already requires (module-scoped fixtures that analyse the real PDFs are built once per file). The assignment depends only on the file names and weights, never on
test order, the Python version or the machine, so every shard computes the same partition and each file runs once. A file with no recorded weight counts as its number of collected tests times the median seconds per test
of the recorded files, so a new test file is still scheduled (and shows up in the weights drift check, test_prereqai_ci_shards.py). Nothing is dropped to shorten the run: the shards' union is the unsharded selection."""
from statistics import median


CI_WORKERS = 4  # pytest -n auto on GitHub's ubuntu-latest runner for a public repository: 4 CPUs, so 4 workers per shard


def _file(unit):
    return unit.split("::")[0]


def makespan(units, weights, workers=1):
    """The predicted wall seconds of one shard: its units grouped by test file (--dist loadfile runs a whole file, heavy tests included, on one worker), the groups placed longest first on the least loaded of
    `workers` workers, and the busiest worker's seconds. With one worker it is the plain sum. A model, not a measurement: it leaves out collection and worker start-up."""
    groups: dict[str, float] = {}
    for unit in units:
        groups[_file(unit)] = groups.get(_file(unit), 0.0) + weights[unit]
    loads = [0.0] * max(1, workers)
    for seconds in sorted(groups.values(), reverse=True):
        loads[loads.index(min(loads))] += seconds
    return max(loads)


def assign(weights, count, workers=1):
    """[[unit, ...] x count]: the units sorted by (-weight, name), each put on the shard whose predicted wall time (`makespan` with `workers`) grows least, then the lightest, then the lowest index. With one worker
    this is plain longest-processing-time-first on the sums. `weights` is {unit: seconds}; a unit is a test file or a heavy test (`file::test`)."""
    if count < 1:
        raise ValueError("at least one shard")
    shards: list[list[str]] = [[] for _ in range(count)]
    loads = [0.0] * count
    for name in sorted(weights, key=lambda n: (-weights[n], n)):
        index = min(range(count), key=lambda i: (makespan(shards[i] + [name], weights, workers) if workers > 1 else 0.0, loads[i], i))
        shards[index].append(name)
        loads[index] += weights[name]
    return [sorted(files) for files in shards]


def parse(spec):
    """(index, count) from "I/N" with 1 <= I <= N; ValueError otherwise."""
    try:
        index, count = (int(part) for part in str(spec).split("/"))
    except ValueError:
        raise ValueError(f"--shard needs I/N such as 2/3, not {spec!r}") from None
    if not 1 <= index <= count:
        raise ValueError(f"--shard {spec}: the index must be from 1 to the count")
    return index, count


def effective_weights(recorded, counts):
    """{file: seconds} for every collected file: its recorded duration, else its test count times the median seconds per test of the recorded files (1.0 when none is recorded)."""
    per_test = [recorded[name] / counts[name] for name in counts if name in recorded and counts[name]]
    unit = median(per_test) if per_test else 1.0
    return {name: recorded.get(name, counts[name] * unit) for name in counts}


HEAVY_SECONDS = 60.0  # a single test this slow is scheduled alone (recorded under "tests"); every other test counts towards its file


def load_recorded(path):
    """{"files": {...}, "tests": {...}} from the weights file. A missing, unreadable or malformed file gives empty weights, so every file is then scheduled by its test count (effective_weights): sharding still partitions the
    selection, only less evenly. Entries that are not non-negative numbers are dropped."""
    import json

    try:
        data = json.loads(open(path, encoding="utf-8").read())
        files, tests = data.get("files", {}), data.get("tests", {})
        if not isinstance(files, dict) or not isinstance(tests, dict):
            raise ValueError("weights are not objects")
    except (OSError, ValueError, AttributeError):
        return {"files": {}, "tests": {}}
    keep = lambda table: {k: float(v) for k, v in table.items() if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0}  # noqa: E731
    return {"files": keep(files), "tests": keep(tests)}


MEASURED = "prereqai-measured "  # the prefix of the per-file lines `--measured` prints into a CI log


def cases(report):
    """{node id: seconds} of every test case in one report: a JUnit report (`pytest --junitxml`, any xdist or serial run) or a CI log holding the `--measured` lines of one (one line per test file, so the
    measurements stay usable where the artifact cannot be downloaded). ValueError for a report with no test case or an unreadable one."""
    import json
    import xml.etree.ElementTree as ElementTree

    found: dict[str, float] = {}
    if MEASURED in report:
        for line in report.splitlines():
            if MEASURED in line:
                name, _, table = line.split(MEASURED, 1)[1].partition(" ")
                for test, seconds in json.loads(table).items():
                    found[f"{name}::{test}"] = float(seconds)
    else:
        try:
            root = ElementTree.fromstring(report)
        except ElementTree.ParseError as error:
            raise ValueError(f"not a JUnit report: {error}") from None
        for case in root.iter("testcase"):
            parts = (case.get("classname") or "").split(".")
            at = next((i for i, part in enumerate(parts) if part.startswith("test_")), None)
            if at is None or case.get("time") is None:
                continue
            node = "/".join(parts[:at + 1]) + ".py::" + "::".join(parts[at + 1:] + [case.get("name") or ""])
            found[node] = found.get(node, 0.0) + float(case.get("time") or 0.0)
    if not found:
        raise ValueError("the report holds no test case")
    return found


def measured_lines(report):
    """The `--measured` lines of one JUnit report: per test file, sorted, `prereqai-measured FILE {"test": seconds, ...}`."""
    import json

    per_file: dict[str, dict[str, float]] = {}
    for node, seconds in cases(report).items():
        name, _, test = node.partition("::")
        per_file.setdefault(name, {})[test] = round(seconds, 3)
    return [f"{MEASURED}{name} {json.dumps(per_file[name], sort_keys=True)}" for name in sorted(per_file)]


def split(seconds_per_test):
    """({file: seconds}, {node id: seconds}) from {node id: seconds}: the seconds of every test of a file summed, except tests of HEAVY_SECONDS or more, which are listed on their own and left out of their file's sum."""
    files: dict[str, float] = {}
    heavy: dict[str, float] = {}
    for node, seconds in seconds_per_test.items():
        name = node.split("::")[0]
        if seconds >= HEAVY_SECONDS:
            heavy[node] = round(seconds, 1)
        else:
            files[name] = files.get(name, 0.0) + seconds
    return {name: round(total, 1) for name, total in sorted(files.items())}, dict(sorted(heavy.items()))


def measure(junit_xml):
    """({file: seconds}, {node id: seconds}) measured by one run, from its JUnit report (see `cases` and `split`). Only what the report holds is returned (a file that did not run is absent)."""
    return split(cases(junit_xml))


def combine(reports):
    """({file: seconds}, {node id: seconds}) from several JUnit reports (CI writes one per shard and Python version): each test's seconds is the median over the reports that ran it, so one slow runner or one
    Python version does not set a weight alone, then the tests are summed per file as in `split`. The shards of one version are disjoint, so with V versions a test has V measurements. The result depends only on
    the reports' contents, never on their order. ValueError when `reports` is empty or any report is unreadable."""
    if not reports:
        raise ValueError("no JUnit report")
    seen: dict[str, list[float]] = {}
    for report in reports:
        for node, seconds in cases(report).items():
            seen.setdefault(node, []).append(seconds)
    return split({node: median(values) for node, values in sorted(seen.items())})


def predict(weights, shards, workers=1):
    """{"loads": [predicted wall seconds per shard (`makespan`)], "ratio": max/min load} of an assignment, the balance the recorded weights predict; ratio is None when a shard is empty."""
    loads = [round(makespan(shard, weights, workers), 1) for shard in shards]
    return {"loads": loads, "ratio": round(max(loads) / min(loads), 3) if loads and min(loads) > 0 else None}


def plan(node_ids, recorded, count, workers=CI_WORKERS):
    """(shards, weights, counts, heavy) for the selected `node_ids`: a recorded heavy test is its own unit, every other test belongs to its file's unit; weights are `effective_weights` of the file units (unmeasured files fall back to
    their test count times the median seconds per test of the measured files), shards are `assign`. conftest.py's --shard and `--verify` share this, so the prediction is the partition CI runs."""
    from collections import Counter

    heavy = recorded.get("tests", {})
    counts = Counter(node if node in heavy else node.split("::")[0] for node in node_ids)
    files = {unit: n for unit, n in counts.items() if unit not in heavy}
    weights = {**effective_weights(recorded.get("files", {}), files), **{unit: heavy[unit] for unit in counts if unit in heavy}}  # a heavy test never sets the fallback seconds per test
    return assign(weights, count, workers), weights, dict(counts), heavy


def merge(recorded, files, heavy, existing_files=()):
    """The weights after a measured run: measured files and heavy tests replace what was recorded for them, recorded files the run did not cover stay (a partial run never erases them), and a file that is now measured as light
    drops its stale heavy entries. Files that no longer exist (`existing_files` given and the name absent) are dropped."""
    out_files = {**recorded.get("files", {}), **files}
    out_tests = {k: v for k, v in recorded.get("tests", {}).items() if k.split("::")[0] not in files}
    out_tests.update(heavy)
    if existing_files:
        present = set(existing_files)
        out_files = {k: v for k, v in out_files.items() if k in present}
        out_tests = {k: v for k, v in out_tests.items() if k.split("::")[0] in present}
    return {"files": dict(sorted(out_files.items())), "tests": dict(sorted(out_tests.items()))}


def collected(args, shard=None):
    """(node ids in collection order, the deselected count) of `pytest --collect-only -q` with `args` (and `--shard shard`)."""
    import re
    import subprocess
    import sys

    command = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "--collect-only", "-q", *args, *(["--shard", shard] if shard else [])]
    done = subprocess.run(command, capture_output=True, text=True)
    ids = [line for line in done.stdout.splitlines() if "::" in line and not line.startswith(" ")]
    match = re.search(r"(\d+)(?:/(\d+))? tests? collected(?: \((\d+) deselected\))?", done.stdout)
    if done.returncode not in (0, 5) or not match:
        raise RuntimeError(f"collection failed ({done.returncode}): {(done.stdout + done.stderr)[-600:]}")
    return ids, int(match.group(3) or 0)


def verify(args, count):
    """Proof that the `count` shards partition the selection of `args`: {"selected", "shards": [{shard, tests, deselected}], "missing", "duplicated", "extra"}; ok when all three lists are empty."""
    whole, _ = collected(args)
    per = []
    for index in range(1, count + 1):
        ids, deselected = collected(args, f"{index}/{count}")
        per.append((index, ids, deselected))
    seen: dict[str, int] = {}
    for _, ids, _ in per:
        for item in ids:
            seen[item] = seen.get(item, 0) + 1
    from pathlib import Path

    recorded = load_recorded(Path(__file__).parent / "tests" / "shard_weights.json")
    shards, weights, counts, _ = plan(whole, recorded, count)
    measured = set(recorded["files"]) | set(recorded["tests"])
    return {"selected": len(whole), "shards": [{"shard": i, "tests": len(ids), "deselected": deselected} for i, ids, deselected in per], "missing": sorted(set(whole) - set(seen)),
            "duplicated": sorted(k for k, v in seen.items() if v > 1), "extra": sorted(set(seen) - set(whole)), "predicted": predict(weights, shards, CI_WORKERS),
            "unmeasured_units": sorted(unit for unit in counts if unit not in measured)}


if __name__ == "__main__":  # python -m backend.ci_shards --verify N [pytest args...]  |  --record JUNIT.xml [JUNIT.xml ...] [WEIGHTS.json]  |  --measured JUNIT.xml
    import json
    import sys

    arguments = sys.argv[1:]
    if arguments[:1] == ["--record"] and len(arguments) >= 2:  # --record REPORT.xml [REPORT.xml ...] [WEIGHTS.json]
        from pathlib import Path

        reports = [Path(a) for a in arguments[1:] if not a.endswith(".json")]  # JUnit reports or saved CI logs with --measured lines
        targets = [a for a in arguments[1:] if a.endswith(".json")]
        if not reports or len(targets) > 1:
            raise SystemExit("usage: python -m backend.ci_shards --record REPORT [REPORT ...] [WEIGHTS.json] (JUnit reports or CI logs)")
        target = Path(targets[0] if targets else Path(__file__).parent / "tests" / "shard_weights.json")
        measured_files, measured_heavy = combine(sorted(p.read_text(encoding="utf-8") for p in reports))
        old = json.loads(target.read_text(encoding="utf-8")) if target.is_file() else {}
        weights = merge(load_recorded(target), measured_files, measured_heavy, [str(p.relative_to(Path(__file__).parent.parent)) for p in (Path(__file__).parent / "tests").glob("test_*.py")])
        target.write_text(json.dumps({"format": old.get("format", "prereqai-shard-weights"), "note": old.get("note", ""), **weights}, indent=1) + "\n", encoding="utf-8")
        print(f"recorded {len(measured_files)} files and {len(measured_heavy)} heavy tests from {len(reports)} reports into {target}")
        raise SystemExit(0)
    if arguments[:1] == ["--measured"] and len(arguments) == 2:  # one JUnit report as per-file lines in a CI log; --record reads a saved log like a report
        from pathlib import Path

        text = Path(arguments[1]).read_text(encoding="utf-8")
        print("\n".join(measured_lines(text)))
        measured_files, measured_heavy = measure(text)
        print(f"{len(measured_files)} files, {len(measured_heavy)} heavy tests, {round(sum(measured_files.values()) + sum(measured_heavy.values()), 1)} test seconds on this runner")
        raise SystemExit(0)
    if len(arguments) < 2 or arguments[0] != "--verify":
        raise SystemExit("usage: python -m backend.ci_shards --verify N [pytest arguments]")
    result = verify(arguments[2:], int(arguments[1]))
    print(json.dumps({**result, "missing": result["missing"][:10], "duplicated": result["duplicated"][:10], "extra": result["extra"][:10], "unmeasured_units": result["unmeasured_units"][:20]}, indent=1))
    raise SystemExit(0 if not (result["missing"] or result["duplicated"] or result["extra"]) and sum(s["tests"] for s in result["shards"]) == result["selected"] else 1)
