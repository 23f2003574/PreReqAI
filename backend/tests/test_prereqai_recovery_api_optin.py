"""The recovery-decision API is opt-in (PREREQAI_ENABLE_RECOVERY_API): off by default it is not mounted and its agent_* packages are not imported at start-up. Each case runs in a fresh interpreter, because the router is mounted when backend.main is imported."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.prereqai
ROOT = Path(__file__).resolve().parents[2]
PROBE = ("import sys, json\nfrom backend.main import app\nfrom starlette.testclient import TestClient\n"
         "c = TestClient(app, base_url='http://127.0.0.1:8000')\n"
         "paths = sorted(p for p in app.openapi()['paths'] if 'recovery' in p)\n"
         "status = c.get('/api/tasks/recovery-decision/readiness').status_code\n"
         "mods = [m for m in sys.modules if m.startswith('backend.')]\n"
         "print(json.dumps({'paths': paths, 'status': status, 'modules': len(mods), 'agent': sum(m.startswith('backend.agent_') for m in mods)}))\n")


def probe(**env):
    base = {k: v for k, v in os.environ.items() if k != "PREREQAI_ENABLE_RECOVERY_API"}
    run = subprocess.run([sys.executable, "-c", PROBE], cwd=ROOT, env={**base, **env}, capture_output=True, text=True, timeout=180)
    assert run.returncode == 0, run.stderr[-800:]
    return json.loads(run.stdout.strip().splitlines()[-1])


@pytest.fixture(scope="module")
def default():
    return probe()


@pytest.fixture(scope="module")
def enabled():
    return probe(PREREQAI_ENABLE_RECOVERY_API="1")


def test_by_default_the_routes_are_not_mounted_and_answer_404(default):
    assert default["paths"] == [] and default["status"] == 404


def test_by_default_no_agent_package_is_imported_by_importing_the_app(default):
    assert default["agent"] == 0


def test_enabling_it_mounts_the_routes_and_loads_the_agent_packages(enabled):
    assert any(path.endswith("/recovery-decision/evaluate") for path in enabled["paths"]) and any("readiness" in path for path in enabled["paths"])
    assert enabled["status"] != 404 and enabled["agent"] >= 200


def test_startup_loads_at_least_two_hundred_fewer_modules_by_default(default, enabled):
    assert enabled["modules"] - default["modules"] >= 200, (enabled["modules"], default["modules"])


@pytest.mark.parametrize("value", ["true", "YES", " on ", "1"])
def test_the_usual_truthy_spellings_enable_it(value):
    assert probe(PREREQAI_ENABLE_RECOVERY_API=value)["agent"] >= 200


@pytest.mark.parametrize("value", ["", "0", "no", "off", "2"])
def test_anything_else_leaves_it_off(value):
    assert probe(PREREQAI_ENABLE_RECOVERY_API=value)["agent"] == 0


def test_the_command_line_recovery_commands_do_not_need_the_api_setting():
    base = {k: v for k, v in os.environ.items() if k != "PREREQAI_ENABLE_RECOVERY_API"}
    run = subprocess.run([sys.executable, "-m", "backend.cli", "recovery-decision", "readiness"], cwd=ROOT, env=base, capture_output=True, text=True, timeout=180)
    assert run.returncode == 0, run.stderr[-500:]
