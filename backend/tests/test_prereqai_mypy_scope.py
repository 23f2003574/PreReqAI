"""The mypy gate must cover every module the shipped entry points import, bodies of untyped functions included."""
import ast
import configparser
from pathlib import Path

import pytest

pytestmark = pytest.mark.prereqai
ROOT = Path(__file__).resolve().parents[2]
ENTRY_POINTS = ("backend.main", "backend.cli")
# Reachable but deliberately not checked, each with its reason. A new module under any other path must be in mypy.ini's `files`.
EXCLUDED = {
    "backend/agent_": "generated agent_* service packages, imported only by the session subsystem's own bookkeeping; none of the learner flows call into them",
    "backend/session/": "generated research_workspace_* projection/receipt modules (319 hidden errors when checked); the session modules the learner flows run on are checked (SESSION_PRODUCT)",
}
# The part of backend/session the shipped app depends on: persistence, learner isolation (LearningSession.owner), the on-disk codec and the cross-worker merge. The prefix above must never hide them.
SESSION_PRODUCT = ("backend/session/__init__.py", "backend/session/session_manager.py", "backend/session/learning_session.py", "backend/session/session_codec.py", "backend/session/session_merge.py")


def _module_path(root, module):
    base = root / Path(*module.split("."))
    if base.with_suffix(".py").is_file():
        return base.with_suffix(".py")
    return base / "__init__.py" if (base / "__init__.py").is_file() else None


def closure(root, entry_points):
    """Relative paths of every backend module reachable from `entry_points` by static imports (lazy imports inside functions included) and the packages that hold them."""
    seen, todo = {}, list(entry_points)
    while todo:
        module = todo.pop()
        path = _module_path(root, module)
        if module in seen or path is None:
            continue
        seen[module] = path
        parts = module.split(".")
        todo += [".".join(parts[:i]) for i in range(1, len(parts))]
        package = module if path.name == "__init__.py" else module.rpartition(".")[0]
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    keep = package.split(".")[: len(package.split(".")) - (node.level - 1)]
                    base = ".".join(keep + ([base] if base else []))
                names = [base] + [f"{base}.{a.name}" for a in node.names]
            todo += [n for n in names if n.startswith("backend")]
    return {str(p.relative_to(root)) for p in seen.values()}


def scope(root):
    config = configparser.ConfigParser()
    config.read(root / "mypy.ini")
    entries = [e.strip() for e in config["mypy"]["files"].replace("\n", " ").split(",") if e.strip()]
    covered = set()
    for entry in entries:
        for found in root.glob(entry) if "*" in entry else ([root / entry] if (root / entry).is_file() else (root / entry).rglob("*.py")):
            covered.add(str(found.relative_to(root)))
    return covered


def unchecked(reachable, covered, excluded=EXCLUDED):
    return sorted(m for m in reachable if m not in covered and not any(m.startswith(prefix) for prefix in excluded))


def test_every_reachable_module_is_checked_or_excluded_with_a_reason():
    assert unchecked(closure(ROOT, ENTRY_POINTS), scope(ROOT)) == []


def test_function_bodies_are_checked():
    config = configparser.ConfigParser()
    config.read(ROOT / "mypy.ini")
    assert config["mypy"].getboolean("check_untyped_defs") is True


def test_the_exclusions_are_few_and_justified():
    assert all(len(reason) > 40 for reason in EXCLUDED.values()) and len(EXCLUDED) <= 2


def test_a_new_shipped_module_outside_the_checked_scope_fails_the_gate(tmp_path):
    (tmp_path / "backend" / "newpkg").mkdir(parents=True)
    (tmp_path / "backend" / "main.py").write_text("from backend.newpkg import thing\n")
    (tmp_path / "backend" / "__init__.py").write_text("")
    (tmp_path / "backend" / "newpkg" / "__init__.py").write_text("")
    (tmp_path / "backend" / "newpkg" / "thing.py").write_text("x = 1\n")
    (tmp_path / "mypy.ini").write_text("[mypy]\nfiles = backend/*.py\n")
    assert unchecked(closure(tmp_path, ["backend.main"]), scope(tmp_path)) == ["backend/newpkg/__init__.py", "backend/newpkg/thing.py"]
    (tmp_path / "mypy.ini").write_text("[mypy]\nfiles = backend/*.py, backend/newpkg\n")
    assert unchecked(closure(tmp_path, ["backend.main"]), scope(tmp_path)) == []


def test_the_session_modules_the_learner_flows_run_on_are_checked():
    reachable = closure(ROOT, ENTRY_POINTS)
    assert set(SESSION_PRODUCT) <= reachable, "the shipped app no longer reaches one of these: update SESSION_PRODUCT"
    assert set(SESSION_PRODUCT) <= scope(ROOT), sorted(set(SESSION_PRODUCT) - scope(ROOT))


def test_the_owner_of_a_session_is_declared_and_never_written_to_its_file():
    """The isolation key is a declared field (mypy used to report `LearningSession has no attribute owner`), and a saved file holds no principal: its folder is its owner."""
    from backend.session import session_codec
    from backend.session.learning_session import LearningSession

    session = LearningSession(paper_title="t")
    assert session.owner == ""
    session.owner = "0123456789abcdef01234567"
    text = session_codec.dumps(session, 4)
    assert b"owner" not in text and b"0123456789abcdef01234567" not in text
    version, restored = session_codec.loads(text)
    assert restored.owner == "" and restored.paper_title == "t" and restored == LearningSession(session_id=session.session_id, paper_title="t", created_at=session.created_at)
