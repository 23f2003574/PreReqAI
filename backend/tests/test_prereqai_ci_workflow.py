"""The CI workflow runs the PreReqAI release checks on the oldest Python the project declares, so 3.10 support is not just a claim."""
import re
from pathlib import Path

from backend.python_version import MINIMUM
from backend.tests import workflow_model as wf

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = (ROOT / ".github" / "workflows" / "prereqai.yml").read_text(encoding="utf-8")
MODEL = wf.parse(WORKFLOW)
JOBS = MODEL["jobs"]
RUNTIME = '"$RUNNER_TEMP/runtime/bin/'


def test_workflow_tests_the_minimum_supported_python():
    versions = JOBS["prereqai"]["strategy"]["matrix"]["python-version"]
    assert f"{MINIMUM[0]}.{MINIMUM[1]}" in versions, "CI must run the oldest Python the code accepts (backend/python_version.py)"


def _installs_are_hashed(job):
    """Every `pip install` of the job installs a hash-pinned lockfile with --require-hashes (or is the pip-audit tool itself)."""
    for step in wf.steps(job):
        for line in str(step.get("run", "")).replace("\\\n", " ").splitlines():
            if "pip install" in line or '/pip" install' in line:
                assert "--require-hashes" in line and ".lock" in line or "pip-audit" in line, line
    return True


def test_every_install_in_the_workflow_uses_a_hashed_lockfile():
    for name, job in JOBS.items():
        assert _installs_are_hashed(job), name
    assert wf.find_step(JOBS["prereqai"], "pip install --require-hashes -r requirements-dev.lock")


def test_workflow_runs_the_release_checks_and_the_readme_quickstart():
    job = JOBS["prereqai"]
    assert "python -m pytest -m prereqai backend/tests" in wf.find_step(job, "PreReqAI product tests")["run"]
    assert "python -m backend.cli prerequisites analyze examples/prerequisites/sample-paper.pdf" in wf.find_step(job, "README quickstart")["run"]


def test_readme_names_the_same_minimum_version():
    assert f"Python {MINIMUM[0]}.{MINIMUM[1]} or newer" in (ROOT / "README.md").read_text(encoding="utf-8")


def test_workflow_uses_least_privilege_a_timeout_and_node24_actions():
    assert re.search(r"^permissions:\s*\n\s+contents: read\b", WORKFLOW, re.MULTILINE)
    assert "timeout-minutes:" in WORKFLOW
    # GitHub runs Node 20 actions (checkout@v4, setup-python@v5) on Node 24 with a deprecation warning
    assert "actions/checkout@v4" not in WORKFLOW and "actions/setup-python@v5" not in WORKFLOW


def test_workflow_starts_the_http_server_from_the_runtime_only_install():
    # TestClient-based tests run with the dev requirements; only a real server in the runtime venv catches a missing runtime package
    job = JOBS["prereqai"]
    step = wf.find_step(job, "README HTTP server with only the runtime requirements")["run"]
    assert RUNTIME + 'python" -m uvicorn backend.main:app' in step
    assert "curl -sf http://127.0.0.1:8000/health" in step
    assert "/api/prerequisites/analyze" in step and "examples/prerequisites/sample-paper.pdf" in step
    # it must come after the runtime venv is created and filled with the hashed runtime lock
    assert wf.step_index(job, "requirements.lock") < wf.step_index(job, "README HTTP server with only the runtime requirements")


def test_runtime_requirements_list_what_the_http_server_needs():
    runtime = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
    for package in ("fastapi", "uvicorn", "python-multipart", "pymupdf", "requests"):
        assert package in runtime, f"{package} is needed to serve the upload endpoint from a runtime-only install"


def test_workflow_runs_every_test_command_of_the_release_checklist():
    # docs/release-checklist.md step 3 lists the release checks; a command missing from CI lets a release blocker pass unnoticed
    checklist = (ROOT / "docs/release-checklist.md").read_text(encoding="utf-8")
    commands = [line.split("#")[0].strip() for line in checklist.splitlines() if line.strip().startswith("python -m pytest")]
    assert len(commands) >= 2
    for command in commands:
        targets = re.findall(r"backend/tests/\S+", command) + (["-m prereqai"] if "-m prereqai" in command else [])
        assert targets, command
        for target in targets:
            assert target in WORKFLOW, f"CI does not run `{target}` from the release checklist command: {command}"


def test_workflow_runs_every_documented_command_group_from_the_runtime_only_install():
    # ask / api-generation / recovery-decision are imported lazily per command: a package missing from requirements.txt that only one needs would pass every other step
    job = JOBS["prereqai"]
    step = wf.find_step(job, "Other documented CLI commands with only the runtime requirements")["run"]
    for command in ("--version", "--help", "prerequisites ask examples/prerequisites/sample-paper.pdf",
                    "api-generation generate --draft examples/api-generation/draft.json", "api-generation check",
                    "recovery-decision readiness", "--tree --resources --plan-file", "--resume"):
        assert command in step, command
    assert 'PY="$RUNNER_TEMP/runtime/bin/python"' in step  # the runtime venv, not the dev environment
    assert wf.step_index(job, "requirements.lock") < wf.step_index(job, "Other documented CLI commands")


def test_workflow_also_runs_the_ask_command_with_only_the_runtime_requirements():
    step = wf.find_step(JOBS["prereqai"], "CLI question answering with only the runtime requirements")["run"]
    assert RUNTIME + 'python" -m backend.cli prerequisites ask' in step and "sample-paper.pdf" in step


# -- mutation tests: the structural checks must fail on a workflow that is really wrong ---------------------------------------------------------------------------------------------------

def _mutated(old, new):
    assert old in WORKFLOW, old
    return wf.parse(WORKFLOW.replace(old, new, 1))["jobs"]


def test_a_workflow_without_the_server_smoke_step_is_detected():
    jobs = _mutated("README HTTP server with only the runtime requirements", "Something unrelated")
    assert wf.find_step(jobs["prereqai"], "README HTTP server with only the runtime requirements") is None


def test_an_unhashed_install_is_detected():
    jobs = _mutated("pip install --require-hashes -r requirements-dev.lock", "pip install -r requirements-dev.txt")
    try:
        _installs_are_hashed(jobs["prereqai"])
    except AssertionError:
        return
    raise AssertionError("an install without --require-hashes passed the check")


def test_an_install_of_a_non_lock_file_is_detected():
    jobs = _mutated("pip install --require-hashes -r requirements-dev.lock", "pip install --require-hashes -r requirements-dev.txt")
    try:
        _installs_are_hashed(jobs["prereqai"])
    except AssertionError:
        return
    raise AssertionError("an install of a requirements .txt passed the check")


def test_a_workflow_that_never_installs_the_runtime_lock_is_detected():
    job = _mutated('"$RUNNER_TEMP/runtime/bin/pip" install --require-hashes -r requirements.lock', "true")["prereqai"]
    try:
        wf.step_index(job, "requirements.lock")
    except AssertionError:
        return
    raise AssertionError("the runtime lock install was removed but the check still found it")


def test_the_parser_reads_block_scalars_lists_and_nested_steps():
    model = wf.parse("jobs:\n  a:\n    strategy:\n      matrix:\n        v: [\"1\", \"2\"]\n    steps:\n      - uses: x@1\n      - name: n\n        run: |\n          one\n          two\n")
    assert model["jobs"]["a"]["strategy"]["matrix"]["v"] == ["1", "2"]
    assert model["jobs"]["a"]["steps"][1] == {"name": "n", "run": "one\ntwo\n"}


def test_the_real_papers_job_runs_the_server_test_without_skips_and_the_live_workflow_stays_manual():
    job = JOBS["real-papers"]
    run = wf.find_step(job, "test_prereqai_real_papers_server.py")["run"]
    assert "--junitxml" in run and wf.find_step(job, "Fail if any real-paper test was skipped") and wf.step_index(job, "--require-hashes") < wf.step_index(job, "test_prereqai_real_papers_server.py")
    live = wf.load("real-paper-live.yml")
    assert list(live["on"]) == ["workflow_dispatch"]  # downloads from arXiv: never on a push or a schedule


def test_every_browser_test_file_runs_in_the_browser_job():
    """The browser job selects the browser tests by glob, so a new test_browser_*.py file runs without anyone editing the workflow; its completeness check counts against pytest's own collection."""
    import fnmatch

    from backend.tests import browser_count

    job = JOBS["browser"]
    collect, run = wf.find_step(job, "--collect-only"), wf.find_step(job, "--junitxml=browser-results.xml")
    assert collect and run and wf.step_index(job, "--collect-only") < wf.step_index(job, "--junitxml=browser-results.xml")
    for step in (collect, run):
        selected = [word for word in str(step["run"]).split() if word.startswith("backend/tests/")]
        assert selected == ["backend/tests/test_browser_*.py"] and "-m browser" in step["run"], step["run"]
        assert all(fnmatch.fnmatch(f"backend/tests/{name}", selected[0]) for name in browser_count.browser_files())
    check = wf.find_step(job, "backend.tests.browser_count")
    assert check and check.get("if") == "always()" and "browser-collected.txt browser-results.xml" in check["run"]
    assert not re.search(r"tests\s*>=\s*\d+", str(job)), "a fixed lower bound let whole files drop out unnoticed"


def _junit(path, tests, skipped=0):
    path.write_text(f'<testsuites><testsuite name="pytest" tests="{tests}" skipped="{skipped}" failures="0" errors="0"/></testsuites>', encoding="utf-8")
    return path


def test_the_browser_count_names_a_file_whose_tests_were_left_out(tmp_path):
    from backend.tests import browser_count

    folder = tmp_path / "tests"
    folder.mkdir()
    for name in ("test_browser_a.py", "test_browser_b.py", "test_browser_new.py"):
        (folder / name).write_text("", encoding="utf-8")
    collected = "backend/tests/test_browser_a.py::test_one\nbackend/tests/test_browser_b.py::test_two[x]\n\n2 tests collected in 0.1s\n"
    found, expected, tests, _ = browser_count.problems(collected, _junit(tmp_path / "r.xml", 2), folder)
    assert expected == 2 and tests == 2 and found == ["no browser test was collected from test_browser_new.py"]  # a new file no selection reaches is named, not silently passed


def test_the_browser_count_fails_on_fewer_run_than_collected_and_on_skips(tmp_path):
    from backend.tests import browser_count

    folder = tmp_path / "tests"
    folder.mkdir()
    (folder / "test_browser_a.py").write_text("", encoding="utf-8")
    collected = "backend/tests/test_browser_a.py::test_one\nbackend/tests/test_browser_a.py::test_two\n"
    assert browser_count.problems(collected, _junit(tmp_path / "ok.xml", 2), folder)[0] == []
    assert browser_count.problems(collected, _junit(tmp_path / "short.xml", 1), folder)[0] == ["2 browser tests were collected but 1 ran"]
    assert browser_count.problems(collected, _junit(tmp_path / "skip.xml", 2, 1), folder)[0] == ["1 browser tests were skipped"]
