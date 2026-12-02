"""The settings registry: every PREREQAI_* name the product reads is registered and documented, an unusable or unknown setting is reported, and a secret is never echoed."""
import ast
import re
from pathlib import Path

import pytest

from backend import settings

pytestmark = pytest.mark.prereqai
ROOT = Path(__file__).resolve().parents[2]
NAME = re.compile(r"PREREQAI_[A-Z0-9_]+")


def names_in_code():
    """The PREREQAI_* names the product code uses as string literals (an environment variable name), found with the parser so a name that only appears in a comment or a sentence is not one."""
    found = {}
    for path in (ROOT / "backend").rglob("*.py"):
        if "tests" in path.parts or path.parts[-2].startswith("agent_") or any(part.startswith("agent_") for part in path.parts):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8", errors="ignore"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and NAME.fullmatch(node.value) and not node.value.endswith("_"):
                found.setdefault(node.value, str(path.relative_to(ROOT)))
    return found


def test_every_setting_the_code_reads_is_registered():
    missing = {name: where for name, where in names_in_code().items() if name not in settings.BY_NAME}
    assert not missing, f"register these in backend/settings.py: {missing}"


def test_every_registered_setting_is_read_somewhere_so_the_registry_does_not_invent_settings():
    used, text = names_in_code(), "".join(p.read_text(errors="ignore") for p in (ROOT / "backend").rglob("*.py") if "tests" not in p.parts)
    unused = [name for name in settings.BY_NAME if name not in used and name not in text]
    assert not unused, unused


def test_the_registry_is_well_formed():
    assert len(settings.BY_NAME) == len(settings.REGISTRY)
    for s in settings.REGISTRY:
        assert s.kind in ("bool", "int", "float", "str", "path", "choice", "list") and s.description and s.default and s.area
        assert s.kind != "choice" or s.choices
    assert {s.name for s in settings.REGISTRY if s.secret} == {"PREREQAI_API_TOKEN", "PREREQAI_API_TOKEN_NEXT", "PREREQAI_API_TOKENS"}


def test_the_settings_document_is_the_registry_rendered():
    assert (ROOT / "docs" / "settings.md").read_text(encoding="utf-8").rstrip() == settings.render_markdown().rstrip()
    assert all(f"`{name}`" in settings.render_markdown() for name in settings.BY_NAME)


def test_the_readme_and_deployment_notes_point_to_the_reference():
    assert "docs/settings.md" in (ROOT / "docs" / "deployment.md").read_text(encoding="utf-8")


def test_a_clean_environment_has_no_problems_and_a_valid_one_none_either():
    assert settings.problems({"HOME": "/x", "PATH": "/bin"}) == []
    assert settings.problems({"PREREQAI_MAX_SAVED_SESSIONS": "50", "PREREQAI_REQUIRE_AUTH": "yes", "PREREQAI_RETRIEVAL": "lexical", "PREREQAI_RATE_ANALYZE": "0", "PREREQAI_SESSION_DIR": "~/s"}) == []
    assert settings.problems({"PREREQAI_MAX_SAVED_SESSIONS": "  ", "PREREQAI_REQUIRE_AUTH": ""}) == []  # blank means unset


@pytest.mark.parametrize("name,value,fragment", [("PREREQAI_MAX_SAVED_SESSIONS", "many", "not a number"), ("PREREQAI_MAX_SAVED_SESSIONS", "-1", "below the minimum"), ("PREREQAI_MAX_SAVED_SESSIONS", "1.5", "whole number"),
                                                  ("PREREQAI_REQUIRE_AUTH", "maybe", "yes/no"), ("PREREQAI_RETRIEVAL", "dense", "one of hybrid, lexical"), ("PREREQAI_RATE_WINDOW_SECONDS", "-3", "below the minimum")])
def test_an_unusable_value_is_named_with_the_default_that_applies(name, value, fragment):
    [message] = settings.problems({name: value})
    assert name in message and fragment in message and "default" in message and repr(value) in message


def test_a_misspelled_setting_is_reported_with_the_nearest_name():
    [message] = settings.problems({"PREREQAI_RATE_ANALYSE": "5"})
    assert "has no effect" in message and "did you mean PREREQAI_RATE_ANALYZE?" in message
    [other] = settings.problems({"PREREQAI_COMPLETELY_UNKNOWN_THING": "1"})
    assert "did you mean" not in other
    assert settings.problems({"PREREQAI_ALLOW_TESTSERVER": "1"}) == []  # an internal setting is known


def test_a_secrets_value_is_never_in_a_message():
    secret = "super-secret-token-value"
    assert settings.problems({"PREREQAI_API_TOKEN": secret}) == []
    assert secret not in " ".join(settings.problems({"PREREQAI_API_TOKENS": secret, "PREREQAI_API_TOKEN_NEXT": secret, "PREREQAI_API_TOKN": secret}))
    fake = settings.Setting("PREREQAI_X", "int", "1", "x", "test", secret=True)
    assert secret not in (settings._bad(fake, secret) or "")
    settings.BY_NAME["PREREQAI_X"] = fake
    try:
        assert secret not in " ".join(settings.problems({"PREREQAI_X": secret}))
    finally:
        del settings.BY_NAME["PREREQAI_X"]


def test_the_startup_check_logs_each_problem_and_health_shows_them_to_an_operator(monkeypatch, caplog, tmp_path):
    from starlette.testclient import TestClient

    from backend.main import app

    monkeypatch.setenv("PREREQAI_RATE_ANALYSE", "5")
    monkeypatch.setenv("PREREQAI_AUTH_DIR", str(tmp_path / "a"))
    monkeypatch.setenv("PREREQAI_SLOTS_DIR", str(tmp_path / "s"))
    for name in ("PREREQAI_API_TOKEN", "PREREQAI_REQUIRE_AUTH", "PREREQAI_API_TOKENS"):
        monkeypatch.delenv(name, raising=False)
    with caplog.at_level("WARNING", logger="prereqai.settings"):
        settings.log_startup()
    assert any("PREREQAI_RATE_ANALYSE" in r.getMessage() and "did you mean" in r.getMessage() for r in caplog.records)
    body = TestClient(app, base_url="http://127.0.0.1:8000").get("/health").json()
    assert any("PREREQAI_RATE_ANALYSE" in w for w in body["warnings"])
    monkeypatch.setenv("PREREQAI_API_TOKEN", "operator-token-1")
    assert "warnings" not in TestClient(app, base_url="http://127.0.0.1:8000").get("/health").json()  # anonymous callers do not see them
