"""The setup instructions work on the platforms a new developer uses: both activation commands are documented, and everything the
quickstart tells a new user to run or install exists in the checkout (the environment folder it creates is git-ignored)."""
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.prereqai

ROOT = Path(__file__).resolve().parents[2]
README = (ROOT / "README.md").read_text()
QUICKSTART = README.split("## Quickstart", 1)[1].split("\n## ", 1)[0]


def test_quickstart_documents_activation_for_posix_and_windows():
    assert "source .venv/bin/activate" in QUICKSTART
    assert ".venv\\Scripts\\activate" in QUICKSTART


def test_quickstart_starts_with_the_download_and_names_every_shell():
    install = QUICKSTART.split("```bash", 1)[1].split("```", 1)[0]
    assert install.index("git clone https://github.com/23f2003574/PreReqAI.git") < install.index("cd PreReqAI") < install.index("pip install")
    assert "source .venv/bin/activate.fish" in QUICKSTART
    assert "http://127.0.0.1:8000/" in QUICKSTART and "python -m uvicorn backend.main:app --port 8000" in QUICKSTART


def test_every_file_the_quickstart_names_exists():
    first_steps = "".join(block.split("```", 1)[0] for block in QUICKSTART.split("```bash")[1:3])  # the install block and the sample-paper block
    named = re.findall(r"(?:-r |analyze )([\w./-]+\.(?:txt|pdf))", first_steps)
    assert {"requirements.txt", "examples/prerequisites/sample-paper.pdf"} <= set(named)
    assert all((ROOT / path).is_file() for path in named), named


def test_the_environment_folder_the_quickstart_creates_is_git_ignored():
    assert ".venv/" in (ROOT / ".gitignore").read_text().splitlines()
