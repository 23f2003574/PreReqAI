"""Every external GitHub Action is pinned to an immutable 40-character commit SHA with its version in a comment, so a moved or hijacked tag cannot change what CI or the release runs."""
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.prereqai

ROOT = Path(__file__).resolve().parents[2]
USES = re.compile(r"^\s*(?:-\s*)?uses:\s*(\S+)(.*)$")
PINNED = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")


def declarations():
    for path in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            match = USES.match(line)
            if match:
                yield path.name, number, match.group(1), match.group(2)


def test_there_are_declarations_to_check():
    assert len(list(declarations())) >= 30


def test_no_action_is_referenced_by_a_movable_tag_or_branch():
    bad = [f"{f}:{n} {ref}" for f, n, ref, _ in declarations() if not ref.startswith("./") and not PINNED.match(ref)]
    assert bad == []


def test_every_pin_names_its_version_in_a_comment():
    bad = [f"{f}:{n} {ref}" for f, n, ref, rest in declarations() if not ref.startswith("./") and not re.search(r"#\s*v\d", rest)]
    assert bad == []


def test_the_same_action_is_pinned_to_one_commit_everywhere():
    seen = {}
    for f, n, ref, _ in declarations():
        name, _, sha = ref.partition("@")
        seen.setdefault(name, set()).add(sha)
    assert {k: v for k, v in seen.items() if len(v) > 1} == {}


def test_the_checker_rejects_a_tag_and_a_short_sha():
    assert not PINNED.match("actions/checkout@v5") and not PINNED.match("actions/checkout@fbc6f39")
    assert PINNED.match("actions/checkout@fbc6f3992d24b796d5a048ff273f7fcc4a7b6c09")


def test_dependabot_still_watches_the_actions():
    text = (ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    assert "github-actions" in text
