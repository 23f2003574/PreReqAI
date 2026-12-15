"""Deterministic test shards for CI: every test FILE belongs to exactly one of N shards, chosen by longest-processing-time-first on recorded per-file durations (backend/tests/shard_weights.json).

Whole files stay together, as `--dist loadfile` already requires (module-scoped fixtures that analyse the real PDFs are built once per file). The assignment depends only on the file names and weights, never on
test order, the Python version or the machine, so every shard computes the same partition and each file runs once. A file with no recorded weight counts as its number of collected tests times the median seconds per test
of the recorded files, so a new test file is still scheduled (and shows up in the weights drift check, test_prereqai_ci_shards.py). Nothing is dropped to shorten the run: the shards' union is the unsharded selection."""
import re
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


def run_order(units, weights):
    """The test files of one shard in the order the workers receive them: the costliest first (its units' seconds summed), ties by name. pytest-xdist hands files out in collection order once its own reordering by
    test count is off (conftest.py turns it off for --shard), and by test count a file holding one test of twenty minutes started last, after its worker had already run a quarter of an hour of other files."""
    cost: dict[str, float] = {}
    for unit in units:
        cost[_file(unit)] = cost.get(_file(unit), 0.0) + weights[unit]
    return sorted(cost, key=lambda name: (-cost[name], name))


def dispatch(groups, workers=CI_WORKERS, detail=False):
    """Wall seconds that `--dist loadfile` needs for `groups` ([[test seconds, ...] per file] in the order the controller hands the files out) on `workers` workers, as pytest-xdist's LoadScopeScheduling does it:
    no more workers than files, one file to each worker, then one more file to every worker with 2 or fewer tests pending, and again whenever a test finishes and its worker has 2 or fewer pending. A worker
    that has just been handed a single long test is therefore given the next file as well, which waits behind it; plain longest-first on the busiest worker (`makespan`) misses that wait. With `detail`,
    (seconds, files, tests) where files and tests are what the worker that finished last ran: a worker never idles while it has work, so those are how the wall time grows per second added to each file or test."""
    import heapq
    from collections import deque

    queue = deque(list(group) for group in groups if group)
    pending: list[deque] = [deque() for _ in range(max(1, min(workers, len(queue))))]
    ran = [[0, 0] for _ in pending]

    def give(index):
        group = queue.popleft()
        pending[index].extend(group)
        ran[index][0] += 1
        ran[index][1] += len(group)

    for index in range(len(pending)):
        if queue:
            give(index)
    for index, worker in enumerate(pending):
        if queue and len(worker) <= 2:
            give(index)
    events = [(worker[0], index) for index, worker in enumerate(pending) if worker]
    heapq.heapify(events)
    end, last = 0.0, 0
    while events:
        now, index = heapq.heappop(events)
        worker = pending[index]
        worker.popleft()
        if now >= end:
            end, last = now, index
        if queue and len(worker) <= 2:
            give(index)
        if worker:
            heapq.heappush(events, (now + worker[0], index))
    return (end, ran[last][0], ran[last][1]) if detail else end


OVERHEAD = {"seconds": 0.0, "per_file": 0.0, "per_test": 0.0}  # no measured overhead: the prediction is the dispatched test seconds alone


def groups(units, weights, counts, per_file=0.0, per_test=0.0):
    """[[test seconds, ...] per file] of one shard in `run_order`: a heavy test (its own unit) keeps its seconds, the other tests of a file share its weight equally (`counts` is {unit: tests}). `per_file` is added to a
    file's first test and `per_test` to every test (the fitted overheads)."""
    by_file: dict[str, list[float]] = {}
    for unit in sorted(units):
        name = _file(unit)
        tests = by_file.setdefault(name, [])
        if unit == name:
            n = max(1, counts.get(unit, 1))
            tests.extend([weights[unit] / n] * n)
        else:
            tests.insert(0, weights[unit])
    out = []
    for name in run_order(units, weights):
        tests = [seconds + per_test for seconds in by_file[name]]
        tests[0] += per_file
        out.append(tests)
    return out


def wall(units, weights, counts, workers=CI_WORKERS, overhead=None):
    """The predicted wall seconds of one shard: its files dispatched as `dispatch` does, plus the fitted start-up seconds and per-file and per-test overheads (`OVERHEAD` when none is given). 0 for an empty shard."""
    cost = {**OVERHEAD, **(overhead or {})}
    if not units:
        return 0.0
    return cost["seconds"] + dispatch(groups(units, weights, counts, cost["per_file"], cost["per_test"]), workers)


MOVABLE = 40  # the costliest units of the slowest shard that `balance` tries to move; the rest are too small to change its wall time


def balance(shards, weights, counts, workers=CI_WORKERS, overhead=None, moves=60):
    """`shards` improved by moving one unit at a time out of the slowest shard (by `wall`) whenever that lowers the slowest shard's wall time, trying its `MOVABLE` costliest units first, for at most `moves` moves. The
    longest-first sums of `assign` are the start; the moves correct for the order in which the workers actually receive the files. Deterministic: it depends only on the units, weights and counts."""
    shards = [sorted(shard) for shard in shards]
    loads = [wall(shard, weights, counts, workers, overhead) for shard in shards]
    for _ in range(moves):
        slow = max(range(len(shards)), key=lambda i: (loads[i], -i))
        best = None
        for unit in sorted(shards[slow], key=lambda u: (-weights[u], u))[:MOVABLE]:
            rest = [u for u in shards[slow] if u != unit]
            left = wall(rest, weights, counts, workers, overhead)
            for target in range(len(shards)):
                if target == slow:
                    continue
                grown = wall(shards[target] + [unit], weights, counts, workers, overhead)
                worst = max([left, grown] + [loads[i] for i in range(len(shards)) if i not in (slow, target)])
                if worst < loads[slow] - 1e-9 and (best is None or worst < best[0]):
                    best = (worst, unit, target, left, grown)
            if best:
                break
        if not best:
            break
        _, unit, target, left, grown = best
        shards[slow].remove(unit)
        shards[target] = sorted(shards[target] + [unit])
        loads[slow], loads[target] = left, grown
    return shards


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
    """{"files": {...}, "tests": {...}} from the weights file, with "overhead" ({"seconds", "per_file", "per_test"}, fitted by `fit_overhead`) when it records one. A missing, unreadable or malformed file gives empty weights, so every file is then scheduled by its test count (effective_weights): sharding still partitions the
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
    overhead = data.get("overhead", {})
    overhead = {k: v for k, v in keep(overhead if isinstance(overhead, dict) else {}).items() if k in OVERHEAD}
    return {"files": keep(files), "tests": keep(tests), **({"overhead": overhead} if overhead else {})}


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


def estimate(shards, weights, counts, workers=CI_WORKERS, overhead=None):
    """{"loads": [predicted wall seconds per shard (`wall`: the files dispatched as pytest-xdist does, plus the overhead)], "ratio": max/min} of an assignment; ratio is None when a shard is empty."""
    loads = [round(wall(shard, weights, counts, workers, overhead), 1) for shard in shards]
    return {"loads": loads, "ratio": round(max(loads) / min(loads), 3) if loads and min(loads) > 0 else None}


SUMMARY = re.compile(r"= shard (\d+)/(\d+): \d+ of \d+ selected tests in \d+ files, estimated ([\d.]+)s, took ([\d.]+)s( \(files longest first\))? =")
JOB = re.compile(r"prereqai \(py([\d.]+), shard (\d+)/(\d+)\)")


def observed(log, workers=CI_WORKERS):
    """{"job", "estimated", "took", "groups"} of one saved shard job log, or None when it has no shard summary line: the estimate the job printed, the seconds pytest took, and the job's own measured tests per file
    in the order its workers received them (costliest first when the summary says "files longest first", else pytest-xdist's own order: most tests first, then collection order)."""
    found = SUMMARY.search(log)
    if not found or MEASURED not in log:
        return None
    job = JOB.search(log)
    per_file: dict[str, list[float]] = {}
    for node, seconds in cases(log).items():
        per_file.setdefault(node.split("::")[0], []).append(seconds)
    if found.group(5):
        names = sorted(per_file, key=lambda name: (-sum(per_file[name]), name))
    else:
        names = sorted(sorted(per_file), key=lambda name: -len(per_file[name]))
    label = f"py{job.group(1)} shard {job.group(2)}/{job.group(3)}" if job else f"shard {found.group(1)}/{found.group(2)}"
    return {"job": label, "estimated": float(found.group(3)), "took": float(found.group(4)), "groups": [per_file[name] for name in names]}


TRIM = 0.10  # `fit_overhead` refits without the shards its first fit misses by more than this share of their seconds


def fit_overhead(observations, workers=CI_WORKERS, steps=200):
    """`_fit` over the observed shards, then once more over those it predicts within `TRIM` of their seconds (at least 3), so that a shard whose tests waited on one another (the shipped gate is computed once
    under a lock shared by the workers, and every waiting test's report counts the wait) does not pull the constants. "shards" is the number of observations the constants rest on."""
    obs = [o for o in observations if o["groups"]]
    if not obs:
        raise ValueError("no observed shard")
    first = _fit(obs, workers, steps)
    close = [o for o in obs if abs(predicted(o, first, workers) - o["took"]) <= TRIM * o["took"]]
    trimmed = 3 <= len(close) < len(obs)
    fitted = _fit(close, workers, steps) if trimmed else first
    return {"seconds": fitted["seconds"], "per_file": fitted["per_file"], "per_test": fitted["per_test"], "shards": len(close) if trimmed else len(obs)}


def predicted(observation, overhead, workers=CI_WORKERS):
    """The wall seconds the dispatch model gives one observed shard ({"groups"}: its own measured tests per file, in the order its workers received them) with `overhead` added."""
    per_file, per_test = overhead.get("per_file", 0.0), overhead.get("per_test", 0.0)
    return overhead.get("seconds", 0.0) + dispatch([[g[0] + per_file + per_test] + [t + per_test for t in g[1:]] for g in observation["groups"] if g], workers)


def _fit(observations, workers=CI_WORKERS, steps=200):
    """{"seconds", "per_file", "per_test"}: the start-up seconds of a shard and the seconds every file and every test add, fitted by least squares so that `dispatch` of each observation's measured tests plus
    them matches the seconds the shard took ({"groups", "took"} per observation, as `observed` gives). The per-file and per-test seconds enter the dispatch (they lengthen the worker that runs the file), so the fit is
    a damped Gauss-Newton descent on the dispatched wall time, whose slope per added second is the files and tests of the worker that finished last: a step is halved until the squared error falls (failing that,
    each constant alone is nudged), and no constant is negative (one that would be is fixed at 0 and the others refitted)."""

    def evaluate(params):
        rows, residuals = [], []
        for o in observations:
            seconds, files, tests = dispatch([[g[0] + params[1] + params[2]] + [t + params[2] for t in g[1:]] for g in o["groups"] if g], workers, detail=True)
            rows.append([1.0, float(files), float(tests)])
            residuals.append(o["took"] - params[0] - seconds)
        return sum(r * r for r in residuals), rows, residuals

    params = [0.0, 0.0, 0.0]
    error, rows, residuals = evaluate(params)
    for _ in range(steps):
        free = [0, 1, 2]
        while True:  # active set: a constant the step would make negative is fixed at 0, and the step is solved again for the others
            solved = _least_squares([[row[i] for i in free] for row in rows], [r + sum(row[i] * params[i] for i in range(3)) for r, row in zip(residuals, rows)]) if free else []
            negative = [i for i, value in zip(free, solved) if value < 0]
            if not negative:
                break
            free = [i for i in free if i not in negative]
        target = [0.0, 0.0, 0.0]
        for i, value in zip(free, solved):
            target[i] = value
        share, moved = 1.0, False
        while share > 1e-3:
            trial = [p + share * (t - p) for p, t in zip(params, target)]
            found = evaluate(trial)
            if found[0] < error:
                params, (error, rows, residuals), moved = trial, found, True
                break
            share /= 2
        scale = [max(1.0, abs(params[0])), max(0.01, abs(params[1])), max(0.001, abs(params[2]))]
        size = 0.25
        while not moved and size > 1e-4:  # where a constant moves a file to another worker the slope jumps and the Gauss-Newton step can point uphill: probe each constant on its own, smaller and smaller
            for i in range(3):
                for sign in (1, -1):
                    trial = list(params)
                    trial[i] = max(0.0, trial[i] + sign * size * scale[i])
                    found = evaluate(trial)
                    if found[0] < error:
                        params, (error, rows, residuals), moved = trial, found, True
                        break
                if moved:
                    break
            size /= 2
        if not moved:
            break
    return {"seconds": round(params[0], 3), "per_file": round(params[1], 4), "per_test": round(params[2], 5), "error": error}


def calibration(jobs, overhead, workers=CI_WORKERS):
    """[{"job", "took", "estimated", "estimate_error", "model", "model_error"} per observed shard], sorted by job: the seconds the shard took, the estimate it printed when it ran and the `predicted` seconds of the
    fitted model on its own measured tests, each error as a signed share of the seconds taken. The estimate's error includes how fast that runner was; the model's does not."""
    out = []
    for job in jobs:
        model = predicted(job, overhead, workers)
        out.append({"job": job["job"], "took": job["took"], "estimated": job["estimated"], "estimate_error": round(job["estimated"] / job["took"] - 1, 3), "model": round(model, 1), "model_error": round(model / job["took"] - 1, 3)})
    return sorted(out, key=lambda row: (row["job"], row["took"]))


def dump(weights):
    """The weights file's text: indented JSON with each "last_run" row on one line."""
    import json

    rows = weights.get("last_run")
    if rows is None:
        return json.dumps(weights, indent=1) + "\n"
    text = json.dumps({**weights, "last_run": "\0rows"}, indent=1)
    return text.replace('"\\u0000rows"', "[\n" + ",\n".join("  " + json.dumps(row) for row in rows) + "\n ]") + "\n"


def _least_squares(rows, values):
    """The x minimising |rows x - values|^2 (normal equations, Gaussian elimination with partial pivoting); a column that is all zero gets 0."""
    n = len(rows[0]) if rows else 0
    a = [[sum(r[i] * r[j] for r in rows) for j in range(n)] + [sum(r[i] * v for r, v in zip(rows, values))] for i in range(n)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col]))
        a[col], a[pivot] = a[pivot], a[col]
        if abs(a[col][col]) < 1e-12:
            continue
        for r in range(n):
            if r != col:
                f = a[r][col] / a[col][col]
                a[r] = [x - f * y for x, y in zip(a[r], a[col])]
    return [a[i][n] / a[i][i] if abs(a[i][i]) >= 1e-12 else 0.0 for i in range(n)]


def plan(node_ids, recorded, count, workers=CI_WORKERS):
    """(shards, weights, counts, heavy) for the selected `node_ids`: a recorded heavy test is its own unit, every other test belongs to its file's unit; weights are `effective_weights` of the file units (unmeasured files fall back to
    their test count times the median seconds per test of the measured files), shards are `assign` refined by `balance` on the dispatched wall time (`wall`, with the recorded overhead). conftest.py's --shard and `--verify` share this, so the prediction is the partition CI runs."""
    from collections import Counter

    heavy = recorded.get("tests", {})
    counts = Counter(node if node in heavy else node.split("::")[0] for node in node_ids)
    files = {unit: n for unit, n in counts.items() if unit not in heavy}
    weights = {**effective_weights(recorded.get("files", {}), files), **{unit: heavy[unit] for unit in counts if unit in heavy}}  # a heavy test never sets the fallback seconds per test
    shards = assign(weights, count, workers)
    if workers > 1:
        shards = balance(shards, weights, counts, workers, recorded.get("overhead"))
    return shards, weights, dict(counts), heavy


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
    """Proof that the `count` shards partition the selection of `args`: {"selected", "shards": [{shard, tests, deselected}], "missing", "duplicated", "extra"}; ok when all three lists are empty. It also gives the
    predicted wall seconds per shard (`estimate`), the recorded overhead, and "last_run": for every shard of the last recorded CI run, the estimate it printed and the fitted model against the seconds it took."""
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

    import json

    path = Path(__file__).parent / "tests" / "shard_weights.json"
    recorded = load_recorded(path)
    shards, weights, counts, _ = plan(whole, recorded, count)
    measured = set(recorded["files"]) | set(recorded["tests"])
    try:
        last_run = json.loads(path.read_text(encoding="utf-8")).get("last_run", [])
    except (OSError, ValueError, AttributeError):
        last_run = []
    return {"selected": len(whole), "shards": [{"shard": i, "tests": len(ids), "deselected": deselected} for i, ids, deselected in per], "missing": sorted(set(whole) - set(seen)),
            "duplicated": sorted(k for k, v in seen.items() if v > 1), "extra": sorted(set(seen) - set(whole)), "predicted": estimate(shards, weights, counts, CI_WORKERS, recorded.get("overhead")),
            "overhead": recorded.get("overhead", {}), "last_run": last_run if isinstance(last_run, list) else [], "unmeasured_units": sorted(unit for unit in counts if unit not in measured)}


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
        texts = sorted(p.read_text(encoding="utf-8") for p in reports)
        measured_files, measured_heavy = combine(texts)
        old = json.loads(target.read_text(encoding="utf-8")) if target.is_file() else {}
        weights = merge(load_recorded(target), measured_files, measured_heavy, [str(p.relative_to(Path(__file__).parent.parent)) for p in (Path(__file__).parent / "tests").glob("test_*.py")])
        extra = {key: old[key] for key in ("overhead", "last_run") if key in old}
        jobs = [found for found in map(observed, texts) if found]
        if jobs:  # saved job logs carry the shard's summary line: fit the overhead on them and keep how far the printed estimate and the fitted model were from what each shard took
            overhead = fit_overhead(jobs)
            extra = {"overhead": overhead, "last_run": calibration(jobs, overhead)}
        target.write_text(dump({"format": old.get("format", "prereqai-shard-weights"), "note": old.get("note", ""), **extra, **weights}), encoding="utf-8")
        print(f"recorded {len(measured_files)} files and {len(measured_heavy)} heavy tests from {len(reports)} reports into {target}" + (f"; overhead {extra['overhead']} from {len(jobs)} shard logs" if jobs else ""))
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
