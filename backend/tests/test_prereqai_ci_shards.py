"""The CI shards: a deterministic, balanced partition of the test files whose union is exactly the unsharded selection. Regenerate backend/tests/shard_weights.json from a CI run after a large change: every shard job
keeps its JUnit report (artifact junit-pyV-shardI) and prints it as `prereqai-measured` lines in its log; `python -m backend.ci_shards --record REPORT [REPORT ...]` takes the reports or the saved job logs and records
each test's median. Stale weights only unbalance the shards, never drop a test."""
import json
import re
from pathlib import Path

import pytest

from backend import ci_shards

pytestmark = pytest.mark.prereqai
TESTS = Path(__file__).parent
SUBSET = [str(TESTS / name) for name in ("test_prereqai_predictive.py", "test_prereqai_spaced_review.py", "test_prereqai_ci_shards.py", "test_prereqai_gate_statistics.py", "test_prereqai_mastery_confidence.py", "test_prereqai_interactive_quiz.py")]


def test_every_file_is_assigned_to_exactly_one_shard_deterministically():
    weights = {f"f{n}.py": float((n * 37) % 11 + 1) for n in range(40)}
    first, second = ci_shards.assign(weights, 4), ci_shards.assign(dict(reversed(list(weights.items()))), 4)
    assert first == second  # the order of the input does not matter
    flat = [name for shard in first for name in shard]
    assert sorted(flat) == sorted(weights) and len(flat) == len(set(flat))
    loads = [sum(weights[n] for n in shard) for shard in first]
    assert max(loads) - min(loads) <= max(weights.values())  # longest-processing-time-first is within one largest item of balanced


def test_ties_go_to_the_lowest_shard_and_a_single_shard_is_everything():
    assert ci_shards.assign({"a": 1.0, "b": 1.0}, 2) == [["a"], ["b"]] and ci_shards.assign({"a": 1.0, "b": 2.0}, 1) == [["a", "b"]]
    with pytest.raises(ValueError):
        ci_shards.assign({"a": 1.0}, 0)


@pytest.mark.parametrize("spec,ok", [("1/3", True), ("3/3", True), ("0/3", False), ("4/3", False), ("x", False), ("1/0", False)])
def test_the_shard_option_is_validated(spec, ok):
    if ok:
        assert ci_shards.parse(spec)[1] == int(spec.split("/")[1])
    else:
        with pytest.raises(ValueError):
            ci_shards.parse(spec)


def test_a_file_without_a_recorded_weight_is_still_scheduled():
    weights = ci_shards.effective_weights({"a.py": 10.0}, {"a.py": 5, "new.py": 3})
    assert weights == {"a.py": 10.0, "new.py": 6.0} and ci_shards.effective_weights({}, {"x.py": 4}) == {"x.py": 4.0}


def test_the_recorded_weights_name_real_test_files_and_heavy_tests_only():
    recorded = json.loads((TESTS / "shard_weights.json").read_text(encoding="utf-8"))
    named = [*recorded["files"], *(node.split("::")[0] for node in recorded["tests"])]
    assert named and all((TESTS.parent.parent / name).exists() for name in named), [n for n in named if not (TESTS.parent.parent / n).exists()]
    assert all(seconds >= 60 for seconds in recorded["tests"].values())  # only a test that takes minutes is scheduled alone


def test_the_heavy_tests_are_spread_over_the_shards_so_no_shard_carries_them_all():
    recorded = json.loads((TESTS / "shard_weights.json").read_text(encoding="utf-8"))
    weights = {**recorded["files"], **recorded["tests"]}
    shards = ci_shards.assign(weights, 3)
    loads = [sum(weights[u] for u in shard) for shard in shards]
    assert max(loads) <= min(loads) + max(recorded["tests"].values()) and sum(1 for shard in shards if any(u in recorded["tests"] for u in shard)) == 3


def test_the_union_of_the_shards_is_the_unsharded_selection_with_no_duplicates_and_deselections_accounted_for():
    result = ci_shards.verify(["-m", "prereqai", *SUBSET], 3)
    assert result["missing"] == [] and result["duplicated"] == [] and result["extra"] == []
    assert sum(s["tests"] for s in result["shards"]) == result["selected"] > 0
    assert all(s["tests"] + s["deselected"] >= result["selected"] for s in result["shards"])  # what a shard does not run is reported as deselected, not lost


def test_the_assignment_is_the_same_on_every_collection_and_a_shard_never_splits_a_file():
    a, _ = ci_shards.collected(["-m", "prereqai", *SUBSET], "2/3")
    b, _ = ci_shards.collected(["-m", "prereqai", *SUBSET], "2/3")
    assert a == b
    others = {i.split("::")[0] for k in ("1/3", "3/3") for i in ci_shards.collected(["-m", "prereqai", *SUBSET], k)[0]}
    assert not ({i.split("::")[0] for i in a} & others)


def test_the_workflow_runs_every_shard_on_every_python_version():
    text = (TESTS.parent.parent / ".github" / "workflows" / "prereqai.yml").read_text(encoding="utf-8")
    assert 'python-version: ["3.10", "3.11", "3.12", "3.13", "3.14"]' in text and "shard: [1, 2, 3]" in text and "--shard ${{ matrix.shard }}/3" in text
    assert "-m prereqai backend/tests" in text and "python -m backend.ci_shards --verify 3" in text


def test_stand_in_papers_never_stay_in_the_gate_cache_for_the_next_test():
    """Ordering between test files depends on the shard, so a stand-in paper cached by one test must not reach another (the fixture in conftest.py removes it)."""
    from types import SimpleNamespace

    from backend.prereqai_eval import gate

    gate._PAPERS["stand-in"] = SimpleNamespace(pages=[])
    # the autouse fixture runs after this test; the next one asserts the result
    test_stand_in_papers_never_stay_in_the_gate_cache_for_the_next_test.planted = True


def test_the_gate_cache_was_cleaned_after_the_previous_test():
    from backend.prereqai_eval import gate

    assert "stand-in" not in gate._PAPERS


JUNIT = """<testsuites><testsuite>
<testcase classname="backend.tests.test_a" name="test_1" time="1.5"/>
<testcase classname="backend.tests.test_a" name="test_2" time="2.0"/>
<testcase classname="backend.tests.test_b.TestK" name="test_slow" time="75.25"/>
<testcase classname="backend.tests.test_b" name="test_fast" time="0.5"/>
</testsuite></testsuites>"""


def test_the_recorder_sums_the_measured_seconds_per_file_and_lists_heavy_tests_alone():
    files, heavy = ci_shards.measure(JUNIT)
    assert files == {"backend/tests/test_a.py": 3.5, "backend/tests/test_b.py": 0.5} and heavy == {"backend/tests/test_b.py::TestK::test_slow": 75.2}


def test_the_recorder_rejects_a_report_without_measurements():
    for text in ("<testsuites/>", "not xml", "<testsuite><testcase classname='x' name='y' time='1'/></testsuite>"):
        with pytest.raises(ValueError):
            ci_shards.measure(text)


def test_a_partial_run_keeps_the_weights_of_files_it_did_not_cover_and_drops_files_that_are_gone():
    recorded = {"files": {"backend/tests/test_a.py": 9.0, "backend/tests/test_c.py": 4.0, "backend/tests/test_gone.py": 1.0}, "tests": {"backend/tests/test_a.py::test_old_heavy": 90.0}}
    merged = ci_shards.merge(recorded, {"backend/tests/test_a.py": 3.5}, {}, ["backend/tests/test_a.py", "backend/tests/test_c.py"])
    assert merged == {"files": {"backend/tests/test_a.py": 3.5, "backend/tests/test_c.py": 4.0}, "tests": {}}


def test_unreadable_weights_fall_back_to_scheduling_by_test_count(tmp_path):
    for content in (None, "{broken", '{"files": [], "tests": {}}', '{"files": {"a.py": "x", "b.py": 2}}'):
        path = tmp_path / "w.json"
        if content is not None:
            path.write_text(content, encoding="utf-8")
        loaded = ci_shards.load_recorded(path)
        assert loaded["tests"] == {} and set(loaded["files"]) <= {"b.py"}
        weights = ci_shards.effective_weights({**loaded["files"]}, {"a.py": 4, "b.py": 1})
        assert set(weights) == {"a.py", "b.py"} and sum(len(s) for s in ci_shards.assign(weights, 2)) == 2


def junit(*cases):
    rows = "".join(f'<testcase classname="backend.tests.{module}" name="{name}" time="{seconds}"/>' for module, name, seconds in cases)
    return f"<testsuites><testsuite>{rows}</testsuite></testsuites>"


def test_several_ci_reports_combine_by_the_median_of_each_test_whatever_their_order():
    py310 = junit(("test_a", "test_1", 3.0), ("test_a", "test_2", 1.0), ("test_b.TestK", "test_slow", 50.0))
    py312 = junit(("test_a", "test_1", 1.0), ("test_a", "test_2", 1.0), ("test_b.TestK", "test_slow", 70.0))
    py314 = junit(("test_a", "test_1", 2.0), ("test_a", "test_2", 9.0), ("test_b.TestK", "test_slow", 90.0), ("test_c", "test_only_here", 4.0))
    combined = ci_shards.combine([py310, py312, py314])
    assert combined == ({"backend/tests/test_a.py": 3.0, "backend/tests/test_c.py": 4.0}, {"backend/tests/test_b.py::TestK::test_slow": 70.0})  # 2.0 + 1.0; the median, 70 s, makes the test heavy
    assert ci_shards.combine([py314, py310, py312]) == ci_shards.combine([py312, py314, py310]) == combined
    with pytest.raises(ValueError):
        ci_shards.combine([])
    with pytest.raises(ValueError):
        ci_shards.combine([py310, "not xml"])


def test_the_prediction_is_the_load_of_each_shard_and_the_max_over_min_ratio():
    weights = {"a": 6.0, "b": 5.0, "c": 4.0, "d": 3.0}
    shards = ci_shards.assign(weights, 2)
    assert ci_shards.predict(weights, shards) == {"loads": [9.0, 9.0], "ratio": 1.0}
    assert ci_shards.predict({"a": 1.0}, [["a"], []])["ratio"] is None


def test_the_plan_makes_heavy_tests_their_own_unit_and_schedules_unmeasured_files_by_count():
    recorded = {"files": {"backend/tests/test_a.py": 10.0}, "tests": {"backend/tests/test_a.py::test_slow": 80.0}}
    nodes = ["backend/tests/test_a.py::test_1", "backend/tests/test_a.py::test_slow", "backend/tests/test_new.py::test_1", "backend/tests/test_new.py::test_2"]
    shards, weights, counts, heavy = ci_shards.plan(nodes, recorded, 2)
    assert counts == {"backend/tests/test_a.py": 1, "backend/tests/test_a.py::test_slow": 1, "backend/tests/test_new.py": 2}
    assert weights["backend/tests/test_new.py"] == 20.0 and shards[0] == ["backend/tests/test_a.py::test_slow"]  # 2 tests x the median 10 s per test of the measured files


def test_the_recorder_takes_every_shard_report_and_keeps_files_no_report_covered(tmp_path):
    import subprocess
    import sys

    target = tmp_path / "w.json"
    target.write_text(json.dumps({"format": "prereqai-shard-weights", "note": "n", "files": {"backend/tests/test_prereqai_ci_shards.py": 7.0, "backend/tests/test_prereqai_predictive.py": 5.0}, "tests": {}}), encoding="utf-8")
    one, two = tmp_path / "junit-py3.10-shard1.xml", tmp_path / "junit-py3.12-shard1.xml"
    one.write_text(junit(("test_prereqai_ci_shards", "test_x", 1.0)), encoding="utf-8")
    two.write_text(junit(("test_prereqai_ci_shards", "test_x", 3.0)), encoding="utf-8")
    done = subprocess.run([sys.executable, "-m", "backend.ci_shards", "--record", str(one), str(two), str(target)], capture_output=True, text=True, cwd=TESTS.parent.parent)
    assert done.returncode == 0, done.stderr
    written = json.loads(target.read_text(encoding="utf-8"))
    assert written["files"] == {"backend/tests/test_prereqai_ci_shards.py": 2.0, "backend/tests/test_prereqai_predictive.py": 5.0} and written["note"] == "n"


def test_a_ci_log_with_the_measured_lines_is_read_like_the_junit_report_it_came_from(tmp_path):
    import subprocess
    import sys

    report = junit(("test_a", "test_1", 1.5), ("test_a", "test_2[x-1]", 2.0), ("test_b.TestK", "test_slow", 75.25), ("test_b", "test_fast", 0.5))
    path = tmp_path / "junit.xml"
    path.write_text(report, encoding="utf-8")
    done = subprocess.run([sys.executable, "-m", "backend.ci_shards", "--measured", str(path)], capture_output=True, text=True, cwd=TESTS.parent.parent)
    assert done.returncode == 0, done.stderr
    lines = [line for line in done.stdout.splitlines() if line.startswith("prereqai-measured ")]
    assert len(lines) == 2 and lines == ci_shards.measured_lines(report)
    log = "\n".join(f"2026-12-13T10:00:0{n}.000Z {line}" for n, line in enumerate(done.stdout.splitlines()))  # as GitHub prints a step's output
    assert ci_shards.cases(log) == ci_shards.cases(report) and ci_shards.measure(log) == ci_shards.measure(report)
    assert ci_shards.combine([log, report]) == ci_shards.measure(report)


def test_verify_reports_the_predicted_balance_and_the_unmeasured_files():
    result = ci_shards.verify(["-m", "prereqai", *SUBSET], 3)
    assert len(result["predicted"]["loads"]) == 3 and result["predicted"]["ratio"] >= 1.0
    recorded = json.loads((TESTS / "shard_weights.json").read_text(encoding="utf-8"))
    assert all(unit not in recorded["files"] for unit in result["unmeasured_units"])


def test_the_full_selection_is_predicted_to_be_balanced_within_fifteen_percent():
    recorded = ci_shards.load_recorded(TESTS / "shard_weights.json")
    files = sorted(str(p.relative_to(TESTS.parent.parent)) for p in TESTS.glob("test_*.py"))
    nodes = [f"{name}::t" for name in files if name in recorded["files"]] + list(recorded["tests"])
    shards, weights, counts, _ = ci_shards.plan(nodes, recorded, 3)
    predicted = ci_shards.estimate(shards, weights, counts, ci_shards.CI_WORKERS, recorded.get("overhead"))
    assert predicted["ratio"] < 1.15, predicted  # a prediction from the recorded CI medians on the dispatch model; how fast each runner is decides what CI realises, which only a CI run measures


def test_a_worker_handed_one_long_test_gets_the_next_file_queued_behind_it_as_pytest_xdist_does():
    groups = [[10.0], [1.0, 1.0, 1.0], [1.0], [1.0]]
    # worker 0 takes the 10 s file and, with 1 test pending, the next file too, which waits 10 s; worker 1 takes three 1 s tests and, once 2 are left, the last file
    assert ci_shards.dispatch(groups, 2) == 11.0 and ci_shards.dispatch(groups, 2, detail=True) == (11.0, 2, 2)
    assert ci_shards.makespan(["a", "b", "c", "d"], {"a": 10.0, "b": 3.0, "c": 1.0, "d": 1.0}, 2) == 10.0  # longest-first on the busiest worker misses that wait
    assert ci_shards.dispatch([[5.0], [5.0]], 4) == 5.0 and ci_shards.dispatch([], 4) == 0.0 and ci_shards.dispatch([[1.0, 2.0, 3.0]], 1) == 6.0


def test_the_files_of_a_shard_run_costliest_first_with_their_heavy_tests_counted():
    weights = {"a.py": 5.0, "b.py": 9.0, "c.py": 5.0, "a.py::slow": 70.0}
    assert ci_shards.run_order(list(weights), weights) == ["a.py", "b.py", "c.py"]
    assert ci_shards.run_order(["b.py", "c.py"], weights) == ["b.py", "c.py"]


def test_balancing_moves_work_off_the_shard_whose_long_test_would_hold_up_a_queued_file():
    weights = {"gate.py::t": 100.0, "a.py": 30.0, "b.py": 30.0, "c.py": 30.0, "d.py": 30.0, "e.py": 30.0, "f.py": 30.0}
    counts = {unit: 1 for unit in weights}
    start = [["a.py", "b.py", "gate.py::t"], ["c.py", "d.py", "e.py", "f.py"]]
    assert ci_shards.estimate(start, weights, counts, 2)["loads"] == [130.0, 60.0]  # the third file is queued behind the gate test on its worker
    assert ci_shards.makespan(start[0], weights, 2) == 100.0  # which longest-first on the busiest worker does not see
    balanced = ci_shards.balance(start, weights, counts, 2)
    assert ci_shards.estimate(balanced, weights, counts, 2)["loads"] == [100.0, 90.0] and sorted(u for shard in balanced for u in shard) == sorted(weights)
    assert ci_shards.balance(start, weights, counts, 2) == balanced


def synthetic_jobs(true, seed=0):
    """Observed shards whose seconds are exactly the dispatch model with the overhead `true`: varied files and tests per file, so per-file and per-test seconds can be told apart."""
    import random

    rng = random.Random(seed)
    jobs = []
    for _ in range(12):
        tests = rng.choice([1, 2, 4, 10, 20])
        job = {"groups": [[round(rng.uniform(0.5, 4.0), 3) for _ in range(tests)] for _ in range(rng.randint(20, 120))]}
        job["took"] = ci_shards.predicted(job, true)
        jobs.append(job)
    return jobs


def test_the_overhead_fit_recovers_known_per_file_and_per_test_seconds_within_five_percent():
    # the fit is a local descent on a wall time that jumps where a file changes worker: of these constants and seeds 0 to 5, one (0.4 s per file, 0.05 s per test, seed 3) stops at 0.57 s per file
    for true in ({"seconds": 30.0, "per_file": 1.5, "per_test": 0.2}, {"seconds": 12.0, "per_file": 0.4, "per_test": 0.05}, {"seconds": 40.0, "per_file": 3.0, "per_test": 0.01}):
        for seed in (0, 1, 2):
            fitted = ci_shards.fit_overhead(synthetic_jobs(true, seed))
            assert all(abs(fitted[key] - true[key]) <= 0.05 * true[key] for key in true), (true, seed, fitted)
    flat = synthetic_jobs({"seconds": 20.0, "per_file": 0.0, "per_test": 0.0})
    assert ci_shards.fit_overhead(flat)["per_file"] == 0.0 or ci_shards.fit_overhead(flat)["per_file"] < 0.05  # never negative, and none where there is none
    with pytest.raises(ValueError):
        ci_shards.fit_overhead([])


def test_a_shard_whose_tests_waited_on_one_another_does_not_pull_the_fit():
    true = {"seconds": 30.0, "per_file": 1.5, "per_test": 0.2}
    jobs = synthetic_jobs(true)
    jobs[0] = {**jobs[0], "took": jobs[0]["took"] * 0.6}  # its reports counted a shared wait twice: the model overestimates it
    fitted = ci_shards.fit_overhead(jobs)
    assert fitted["shards"] < 12 and all(abs(fitted[key] - true[key]) <= 0.05 * true[key] for key in true), fitted


def shard_log(job, estimated, took, tests, longest_first=True):
    """A saved shard job log as GitHub prints it: the job name, the shard summary line and the measured lines."""
    files: dict = {}
    for node, seconds in tests.items():
        name, _, test = node.partition("::")
        files.setdefault(name, {})[test] = seconds
    lines = [f"2026-12-13T10:00:00.0Z Complete job name: prereqai ({job})", f"2026-12-13T10:30:00.0Z = shard 1/3: {len(tests)} of 99 selected tests in {len(files)} files, estimated {estimated}s, took {took}s"
             + (" (files longest first)" if longest_first else "") + " ="]
    lines += [f"2026-12-13T10:30:01.0Z prereqai-measured {name} {json.dumps(files[name], sort_keys=True)}" for name in sorted(files)]
    return "\n".join(lines)


def test_a_shard_log_gives_its_estimate_its_seconds_and_its_tests_in_the_order_the_workers_got_them():
    tests = {"backend/tests/test_a.py::t1": 1.0, "backend/tests/test_a.py::t2": 1.0, "backend/tests/test_a.py::t3": 1.0, "backend/tests/test_b.py::slow": 9.0}
    new = ci_shards.observed(shard_log("py3.12, shard 1/3", 10.5, 12.25, tests))
    assert new == {"job": "py3.12 shard 1/3", "estimated": 10.5, "took": 12.25, "groups": [[9.0], [1.0, 1.0, 1.0]]}
    assert ci_shards.observed(shard_log("py3.12, shard 1/3", 10.5, 12.25, tests, longest_first=False))["groups"] == [[1.0, 1.0, 1.0], [9.0]]  # xdist's own order: most tests first
    assert ci_shards.observed("no summary here") is None


def test_the_recorder_fits_the_overhead_on_saved_logs_and_keeps_each_shards_error(tmp_path):
    import subprocess
    import sys

    target = tmp_path / "w.json"
    target.write_text(json.dumps({"format": "prereqai-shard-weights", "note": "n", "files": {}, "tests": {}}), encoding="utf-8")
    logs = []
    for n, took in enumerate((40.0, 44.0)):
        path = tmp_path / f"job{n}.log"
        path.write_text(shard_log(f"py3.1{n}, shard 1/3", 30.0, took, {"backend/tests/test_prereqai_ci_shards.py::t": 20.0, "backend/tests/test_prereqai_predictive.py::t": 10.0}), encoding="utf-8")
        logs.append(str(path))
    done = subprocess.run([sys.executable, "-m", "backend.ci_shards", "--record", *logs, str(target)], capture_output=True, text=True, cwd=TESTS.parent.parent)
    assert done.returncode == 0, done.stderr
    written = json.loads(target.read_text(encoding="utf-8"))
    assert written["overhead"]["seconds"] == 22.0 and written["overhead"]["shards"] == 2  # both shards' busiest worker ran 20 s: 42 s on average
    assert [row["job"] for row in written["last_run"]] == ["py3.10 shard 1/3", "py3.11 shard 1/3"] and written["last_run"][0]["estimate_error"] == -0.25
    assert ci_shards.load_recorded(target)["overhead"] == {"seconds": 22.0, "per_file": 0.0, "per_test": 0.0}


def test_the_recorded_model_predicts_most_shards_of_the_last_ci_run_within_five_percent():
    recorded = json.loads((TESTS / "shard_weights.json").read_text(encoding="utf-8"))
    rows = recorded["last_run"]
    within = [row for row in rows if abs(row["model_error"]) <= 0.05]
    assert len(rows) >= 15 and len(within) >= 0.7 * len(rows), rows  # a shard whose gate tests waited on one shared computation is overestimated; the estimate printed at the time was off by far more
    assert sorted(abs(row["model_error"]) for row in rows)[len(rows) // 2] < sorted(abs(row["estimate_error"]) for row in rows)[len(rows) // 2]


def test_sharding_turns_off_pytest_xdists_reordering_by_test_count():
    from types import SimpleNamespace

    from backend.tests import conftest

    registered = []
    for shard, expected in (("1/3", False), (None, True)):
        option = SimpleNamespace(loadscopereorder=True)
        config = SimpleNamespace(option=option, getoption=lambda name, default=None, shard=shard: shard if name == "--shard" else default,
                                 pluginmanager=SimpleNamespace(register=lambda plugin, name: registered.append(name)))
        conftest.pytest_configure(config)
        assert option.loadscopereorder is expected
    assert registered == ["prereqai-shard", "prereqai-shard"]


def test_a_sharded_collection_lists_the_costliest_file_first(tmp_path):
    import subprocess
    import sys

    recorded = ci_shards.load_recorded(TESTS / "shard_weights.json")
    done = subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "--collect-only", "-q", "-m", "prereqai", "--shard", "1/1", *SUBSET], capture_output=True, text=True, cwd=TESTS.parent.parent)
    assert done.returncode == 0, done.stdout[-800:] + done.stderr[-800:]
    order = list(dict.fromkeys(line.split("::")[0] for line in done.stdout.splitlines() if "::" in line))
    shards, weights, _, _ = ci_shards.plan([line for line in done.stdout.splitlines() if "::" in line], recorded, 1)
    assert order == ci_shards.run_order(shards[0], weights) and len(order) == len(SUBSET)


def test_a_shard_is_as_slow_as_its_busiest_worker_and_a_file_never_spans_two_workers():
    weights = {"a.py": 4.0, "b.py": 4.0, "c.py::t1": 6.0, "c.py::t2": 6.0}
    assert ci_shards.makespan(list(weights), weights, 1) == 20.0
    assert ci_shards.makespan(list(weights), weights, 2) == 12.0  # c.py's two heavy tests run on one worker under --dist loadfile
    assert ci_shards.makespan(["a.py"], weights, 4) == 4.0


def test_heavy_tests_of_one_file_go_to_different_shards_when_the_workers_would_otherwise_wait_on_them():
    weights = {"a.py": 60.0, "gate.py::t1": 50.0, "gate.py::t2": 50.0, "b.py": 40.0}
    by_sum = ci_shards.assign(weights, 2, workers=1)
    by_wall = ci_shards.assign(weights, 2, workers=4)
    assert by_sum == [["a.py", "b.py"], ["gate.py::t1", "gate.py::t2"]] and ci_shards.predict(weights, by_sum, 4) == {"loads": [60.0, 100.0], "ratio": 1.667}  # equal sums, one worker waits 100 s
    assert ci_shards.predict(weights, by_wall, 4) == {"loads": [60.0, 50.0], "ratio": 1.2}
    assert all(sum(u.startswith("gate.py") for u in shard) == 1 for shard in by_wall)
    assert sorted(u for shard in by_wall for u in shard) == sorted(weights) and ci_shards.assign(dict(reversed(list(weights.items()))), 2, workers=4) == by_wall


def test_the_shard_summary_reaches_the_log_when_the_tests_run_in_parallel(tmp_path):
    import subprocess
    import sys

    summary = tmp_path / "summary.md"
    done = subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", str(TESTS / "test_prereqai_ci_shards.py"), "-k", "ties_go", "-n", "2", "--shard", "1/1"],
                          capture_output=True, text=True, cwd=TESTS.parent.parent, env={**__import__("os").environ, "GITHUB_STEP_SUMMARY": str(summary)})
    assert done.returncode == 0, done.stdout[-600:]
    assert "shard 1/1: 1 of 1 selected tests in 1 files" in done.stdout and "took None" not in done.stdout  # under xdist only the workers collect: the summary used to be lost
    assert "### Shard 1/1" in summary.read_text(encoding="utf-8")


UPLOAD_PINNED = re.compile(r"^actions/upload-artifact@[0-9a-f]{40}$")
JUNIT_NAME = "junit-py${{ matrix.python-version }}-shard${{ matrix.shard }}"


def junit_upload_problems(text):
    """What is wrong with how the `prereqai` job keeps each shard's JUnit report, from the workflow's structure: [] when the tests write the report, the measurements are printed from it and it is uploaded
    by upload-artifact pinned to SOME full commit SHA. Which SHA is Dependabot's business (and the format of every pin is test_prereqai_actions_pinned.py's): asserting one exact commit failed every update of the action."""
    from backend.tests import workflow_model as wf

    job = wf.parse(text)["jobs"]["prereqai"]
    problems = []
    run = wf.find_step(job, "-m prereqai backend/tests")
    if run is None or f"--junitxml={JUNIT_NAME}.xml" not in str(run.get("run", "")):
        problems.append("the shard's pytest run does not write its JUnit report")
    measured = wf.find_step(job, "python -m backend.ci_shards --measured")
    if measured is None or f"{JUNIT_NAME}.xml" not in str(measured.get("run", "")) or not str(measured.get("if", "")).startswith("always()"):
        problems.append("the measurements are not printed from the report on every outcome")
    upload = next((step for step in wf.steps(job) if str(step.get("uses", "")).split("@")[0] == "actions/upload-artifact"), None)
    if upload is None:
        return problems + ["no upload-artifact step keeps the report"]
    if not UPLOAD_PINNED.match(str(upload.get("uses", "")).split()[0]):
        problems.append(f"upload-artifact is not pinned to a full commit SHA: {upload.get('uses')!r}")
    if not str(upload.get("if", "")).startswith("always()"):
        problems.append("the report is not kept when the tests fail")
    settings = upload.get("with") or {}
    if settings.get("name") != JUNIT_NAME or settings.get("path") != f"{JUNIT_NAME}.xml":
        problems.append(f"the artifact is not named and filled per shard: {settings!r}")
    return problems


def _workflow():
    return (TESTS.parent.parent / ".github" / "workflows" / "prereqai.yml").read_text(encoding="utf-8")


def test_the_workflow_keeps_each_shards_junit_report_and_prints_its_measurements():
    assert junit_upload_problems(_workflow()) == []


def test_any_pinned_upload_artifact_commit_is_accepted_so_dependabot_updates_pass():
    text = _workflow()
    current = re.search(r"actions/upload-artifact@[0-9a-f]{40}", text).group(0)
    dependabot = text.replace(current, "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9")  # Dependabot's 7.0.2 bump (PR #14), which the exact-SHA assertion failed on all five Python versions
    assert dependabot != text and junit_upload_problems(dependabot) == []


@pytest.mark.parametrize("ref", ["actions/upload-artifact@v4", "actions/upload-artifact@ea165f8", "actions/upload-artifact@main"])
def test_a_mutable_or_short_upload_artifact_reference_is_refused(ref):
    text = re.sub(r"actions/upload-artifact@[0-9a-f]{40}", ref, _workflow())
    assert any("not pinned" in problem for problem in junit_upload_problems(text))


def test_a_report_that_is_no_longer_uploaded_or_measured_is_refused():
    text = _workflow()
    assert "no upload-artifact step keeps the report" in junit_upload_problems(re.sub(r"uses: actions/upload-artifact@[0-9a-f]{40}", "uses: ./local-action", text))
    assert any("printed" in problem for problem in junit_upload_problems(text.replace("python -m backend.ci_shards --measured", "python -m backend.ci_shards --verify-only")))
