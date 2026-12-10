"""The CI shards: a deterministic, balanced partition of the test files whose union is exactly the unsharded selection. Regenerate backend/tests/shard_weights.json from a run with
`python -m pytest -m prereqai backend/tests -q -n 4 --dist loadfile --durations=0` summed per file (the file lists seconds per test file) after a large change; stale weights only unbalance the shards, never drop a test."""
import json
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
