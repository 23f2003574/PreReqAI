"""The browser job's completeness check: every browser test that pytest collected from backend/tests/test_browser_*.py ran, none was skipped, and every test_browser_*.py file of the repository contributed.

python -m backend.tests.browser_count COLLECTED.txt RESULTS.xml  (COLLECTED: `pytest --collect-only -q` output; RESULTS: the JUnit report of the run). Exit 1 with the reason otherwise. The expected count comes
from the collection, not from a number written in the workflow, so a test added to any browser file is counted the day it is added, and a file whose tests stop being collected is named."""
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

TESTS = Path(__file__).resolve().parent


def browser_files(folder=TESTS):
    return sorted(path.name for path in Path(folder).glob("test_browser_*.py"))


def collected(text):
    """The node ids `pytest --collect-only -q` printed."""
    return [line.strip() for line in text.splitlines() if "::" in line and not line.startswith(("=", " "))]


def junit_counts(path):
    root = ET.parse(path).getroot()
    suites = [root] if root.tag == "testsuite" else list(root)
    return sum(int(s.get("tests", 0)) for s in suites), sum(int(s.get("skipped", 0)) for s in suites)


def problems(collected_text, results_path, folder=TESTS):
    ids = collected(collected_text)
    found = []
    files_seen = {node.split("::")[0].rsplit("/", 1)[-1] for node in ids}
    missing = [name for name in browser_files(folder) if name not in files_seen]
    if missing:
        found.append(f"no browser test was collected from {', '.join(missing)}")
    tests, skipped = junit_counts(results_path)
    if tests != len(ids):
        found.append(f"{len(ids)} browser tests were collected but {tests} ran")
    if skipped:
        found.append(f"{skipped} browser tests were skipped")
    return found, len(ids), tests, skipped


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    found, expected, tests, skipped = problems(Path(argv[0]).read_text(encoding="utf-8"), argv[1])
    print(f"{tests} browser tests ran of {expected} collected from {len(browser_files())} files, {skipped} skipped")
    for problem in found:
        print("FAIL: " + problem)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
