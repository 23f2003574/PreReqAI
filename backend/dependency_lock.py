"""Checks of the hash-pinned dependency lockfiles (requirements.lock, requirements-dev.lock, requirements-browser.lock) and the gate on a pip-audit report.

The lockfiles are generated from the requirements*.txt files with `uv pip compile --universal --python-version 3.10 --generate-hashes` (see docs/dependencies.md) and installed with `pip install --require-hashes`, so
every build gets the same files, verified by hash. `check` fails when a lockfile has a package that is not pinned with == and at least one hash, or when a package a requirements file names is missing from its lockfile;
`audit` fails when a pip-audit JSON report lists a known vulnerability for any pinned package. Usage: python -m backend.dependency_lock check [ROOT] | audit REPORT.json"""
from typing import Any
import json
import re
import sys
from pathlib import Path

PAIRS = (("requirements.txt", "requirements.lock"), ("requirements-dev.txt", "requirements-dev.lock"), ("requirements-browser.txt", "requirements-browser.lock"))
_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")


def normal(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def parse_lock(text):
    """{normalised name: [(version, number of hashes)]} for a lockfile (a package may appear once per environment marker); a line that is not pinned with == is returned under the key None."""
    entries: dict[Any, Any] = {}
    for line in text.replace("\\\n", " ").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?==([^\s;]+)", stripped)
        if match is None:
            entries.setdefault(None, []).append(stripped)
            continue
        entries.setdefault(normal(match.group(1)), []).append((match.group(2), len(re.findall(r"--hash=sha256:[0-9a-f]{64}", stripped))))
    return entries


def requirement_names(path, seen=None):
    """The package names a requirements file asks for, following -r includes."""
    path, names = Path(path), set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if line.startswith("-r "):
            names |= requirement_names(path.parent / line[3:].strip())
        elif line and not line.startswith("-"):
            match = _NAME.match(line)
            if match:
                names.add(normal(match.group(1)))
    return names


def check(root="."):
    """The problems of the lockfiles under `root` (an empty list when they are sound)."""
    root, problems = Path(root), []
    for source, lock in PAIRS:
        if not (root / lock).exists():
            problems.append(f"{lock} is missing (generate it: see docs/dependencies.md)")
            continue
        entries = parse_lock((root / lock).read_text(encoding="utf-8"))
        for line in entries.pop(None, []):
            problems.append(f"{lock}: {line!r} is not pinned with ==")
        for name, versions in entries.items():
            for version, hashes in versions:
                if not hashes:
                    problems.append(f"{lock}: {name}=={version} has no hash")
        for name in sorted(requirement_names(root / source) - set(entries)):
            problems.append(f"{lock}: {name} is required by {source} but is not locked")
    return problems


def audit(report):
    """The problems in a pip-audit JSON report (a dict or its text): one per vulnerable pinned package, naming the advisory and the fixed versions."""
    data = json.loads(report) if isinstance(report, (str, bytes)) else report
    problems = []
    for dependency in data.get("dependencies", []):
        for vulnerability in dependency.get("vulns", []):
            fixes = ", ".join(vulnerability.get("fix_versions") or []) or "no fixed version yet"
            problems.append(f"{dependency['name']}=={dependency.get('version', '?')}: {vulnerability.get('id', 'unknown advisory')} (fixed in: {fixes})")
    return problems


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["check"]:
        problems = check(argv[1] if len(argv) > 1 else ".")
        label = "lockfiles"
    elif argv[:1] == ["audit"] and len(argv) == 2:
        problems = audit(Path(argv[1]).read_text(encoding="utf-8"))
        label = "dependency audit"
    else:
        print(__doc__.splitlines()[-1], file=sys.stderr)
        return 2
    for problem in problems:
        print(f"error: {problem}", file=sys.stderr)
    print(f"{label}: {'FAILED, ' + str(len(problems)) + ' problem(s)' if problems else 'ok'}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
