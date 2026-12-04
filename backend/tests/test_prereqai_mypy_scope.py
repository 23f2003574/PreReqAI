"""The type-checking gate covers the shipped modules it claims to: every module in runtime_modules.json is either inside mypy.ini's `files` or in a package listed here as deliberately unchecked."""
import configparser
import json
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.prereqai
ROOT = Path(__file__).resolve().parents[2]
# Shipped packages that are NOT type-checked, each a generated-service or infrastructure package outside the learner product. A newly shipped package must be checked or added here on purpose.
UNCHECKED_PREFIXES = ("backend/agent_", "backend/api_", "backend/code_", "backend/compilation_", "backend/transformation_", "backend/notebook_", "backend/session/", "backend/navigation/", "backend/interaction/",
                      "backend/workflows/", "backend/engine/", "backend/platform/", "backend/pipeline/", "backend/test_generation/", "backend/generated_code_review/", "backend/input_", "backend/output_",
                      "backend/serialization/", "backend/docs/", "backend/prereqai_eval/", "backend/web/")


def scope():
    parser = configparser.ConfigParser()
    parser.read(ROOT / "mypy.ini")
    return [entry.strip() for entry in parser["mypy"]["files"].split(",")]


def checked(module, entries):
    for entry in entries:
        if entry == "backend/*.py" and re.fullmatch(r"backend/[^/]+\.py", module):
            return True
        if entry.endswith(".py") and entry != "backend/*.py" and module == entry:
            return True
        if not entry.endswith(".py") and module.startswith(entry.rstrip("/") + "/"):
            return True
    return False


def shipped():
    return [m for m in json.loads((ROOT / "backend" / "runtime_modules.json").read_text())["modules"] if m.endswith(".py")]


def test_every_shipped_llm_module_is_inside_the_mypy_scope():
    llm = [m for m in shipped() if m.startswith("backend/llm/")]
    assert len(llm) > 100 and "backend/llm" in scope()
    assert [m for m in llm if not checked(m, scope())] == []


def test_a_shipped_module_outside_the_scope_must_belong_to_a_listed_unchecked_package():
    stray = [m for m in shipped() if not checked(m, scope()) and not m.startswith(UNCHECKED_PREFIXES)]
    assert stray == [], f"these shipped modules are neither type-checked nor in UNCHECKED_PREFIXES: {stray[:10]}"


def test_the_scope_check_detects_a_newly_shipped_unchecked_package():
    assert not checked("backend/newpkg/service.py", scope()) and not "backend/newpkg/service.py".startswith(UNCHECKED_PREFIXES)
    assert checked("backend/llm/retry/service.py", scope()) and not checked("backend/llm/retry/service.py", [e for e in scope() if e != "backend/llm"])


def test_the_llm_package_is_checked_without_ignore_errors_or_type_ignore_comments():
    assert not re.search(r"^\s*ignore_errors\s*=", (ROOT / "mypy.ini").read_text(), re.M)
    assert [str(p) for p in (ROOT / "backend" / "llm").rglob("*.py") if "type: ignore" in p.read_text(encoding="utf-8")] == []
