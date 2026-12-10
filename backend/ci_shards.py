"""Deterministic test shards for CI: every test FILE belongs to exactly one of N shards, chosen by longest-processing-time-first on recorded per-file durations (backend/tests/shard_weights.json).

Whole files stay together, as `--dist loadfile` already requires (module-scoped fixtures that analyse the real PDFs are built once per file). The assignment depends only on the file names and weights, never on
test order, the Python version or the machine, so every shard computes the same partition and each file runs once. A file with no recorded weight counts as its number of collected tests times the median seconds per test
of the recorded files, so a new test file is still scheduled (and shows up in the weights drift check, test_prereqai_ci_shards.py). Nothing is dropped to shorten the run: the shards' union is the unsharded selection."""
from statistics import median


def assign(weights, count):
    """[[file, ...] x count]: the files sorted by (-weight, name), each put on the currently lightest shard (the lowest index on a tie). `weights` is {file: seconds}."""
    if count < 1:
        raise ValueError("at least one shard")
    shards: list[list[str]] = [[] for _ in range(count)]
    loads = [0.0] * count
    for name in sorted(weights, key=lambda n: (-weights[n], n)):
        index = min(range(count), key=lambda i: (loads[i], i))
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


def measure(junit_xml):
    """({file: seconds}, {node id: seconds}) measured by one run, from its JUnit report (`pytest --junitxml`, any xdist or serial run): the seconds of every test of a file summed, except tests of HEAVY_SECONDS or more,
    which are listed on their own and left out of their file's sum. Only what the report holds is returned (a file that did not run is absent); ValueError for a report with no test case or an unreadable one."""
    import xml.etree.ElementTree as ElementTree

    try:
        root = ElementTree.fromstring(junit_xml)
    except ElementTree.ParseError as error:
        raise ValueError(f"not a JUnit report: {error}") from None
    files: dict[str, float] = {}
    heavy: dict[str, float] = {}
    cases = 0
    for case in root.iter("testcase"):
        parts = (case.get("classname") or "").split(".")
        at = next((i for i, part in enumerate(parts) if part.startswith("test_")), None)
        if at is None or case.get("time") is None:
            continue
        cases += 1
        name, seconds = "/".join(parts[:at + 1]) + ".py", float(case.get("time") or 0.0)
        if seconds >= HEAVY_SECONDS:
            heavy[f"{name}::{'::'.join(parts[at + 1:] + [case.get('name') or ''])}"] = round(seconds, 1)
        else:
            files[name] = files.get(name, 0.0) + seconds
    if not cases:
        raise ValueError("the report holds no test case")
    return {name: round(total, 1) for name, total in sorted(files.items())}, dict(sorted(heavy.items()))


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
    return {"selected": len(whole), "shards": [{"shard": i, "tests": len(ids), "deselected": deselected} for i, ids, deselected in per], "missing": sorted(set(whole) - set(seen)),
            "duplicated": sorted(k for k, v in seen.items() if v > 1), "extra": sorted(set(seen) - set(whole))}


if __name__ == "__main__":  # python -m backend.ci_shards --verify N [pytest args...]  |  --record JUNIT.xml [WEIGHTS.json]
    import json
    import sys

    arguments = sys.argv[1:]
    if arguments[:1] == ["--record"] and len(arguments) in (2, 3):
        from pathlib import Path

        target = Path(arguments[2] if len(arguments) == 3 else Path(__file__).parent / "tests" / "shard_weights.json")
        measured_files, measured_heavy = measure(Path(arguments[1]).read_text(encoding="utf-8"))
        old = json.loads(target.read_text(encoding="utf-8")) if target.is_file() else {}
        weights = merge(load_recorded(target), measured_files, measured_heavy, [str(p.relative_to(Path(__file__).parent.parent)) for p in (Path(__file__).parent / "tests").glob("test_*.py")])
        target.write_text(json.dumps({"format": old.get("format", "prereqai-shard-weights"), "note": old.get("note", ""), **weights}, indent=1) + "\n", encoding="utf-8")
        print(f"recorded {len(measured_files)} files and {len(measured_heavy)} heavy tests into {target}")
        raise SystemExit(0)
    if len(arguments) < 2 or arguments[0] != "--verify":
        raise SystemExit("usage: python -m backend.ci_shards --verify N [pytest arguments]")
    result = verify(arguments[2:], int(arguments[1]))
    print(json.dumps({**result, "missing": result["missing"][:10], "duplicated": result["duplicated"][:10], "extra": result["extra"][:10]}, indent=1))
    raise SystemExit(0 if not (result["missing"] or result["duplicated"] or result["extra"]) and sum(s["tests"] for s in result["shards"]) == result["selected"] else 1)
