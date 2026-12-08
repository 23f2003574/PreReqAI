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


if __name__ == "__main__":  # python -m backend.ci_shards --verify N [pytest args...]
    import json
    import sys

    arguments = sys.argv[1:]
    if len(arguments) < 2 or arguments[0] != "--verify":
        raise SystemExit("usage: python -m backend.ci_shards --verify N [pytest arguments]")
    result = verify(arguments[2:], int(arguments[1]))
    print(json.dumps({**result, "missing": result["missing"][:10], "duplicated": result["duplicated"][:10], "extra": result["extra"][:10]}, indent=1))
    raise SystemExit(0 if not (result["missing"] or result["duplicated"] or result["extra"]) and sum(s["tests"] for s in result["shards"]) == result["selected"] else 1)
