"""The image carries what the product loads and nothing else (backend/runtime_image.py): a manifest of the modules the workflows import, a stager, and a staged tree that really serves the product."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from backend import runtime_image as image

pytestmark = pytest.mark.prereqai
ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = (ROOT / "Dockerfile").read_text()


@pytest.fixture(scope="module")
def loaded():
    return image.scenarios()


@pytest.fixture(scope="module")
def staged(tmp_path_factory):
    dest = tmp_path_factory.mktemp("staged")
    image.stage(dest)
    return dest


def test_every_module_a_scenario_loads_is_in_the_manifest(loaded):
    """Fails when code starts importing a module the manifest lacks: regenerate it with `python -m backend.runtime_image manifest` (and review what it added)."""
    manifest = set(image.load())
    missing = {name: sorted(modules - manifest) for name, modules in loaded.items() if modules - manifest}
    assert not missing, missing


def test_the_manifest_has_no_stale_entry_and_every_file_exists(loaded):
    manifest = set(image.load())
    union = set().union(*loaded.values())
    assert manifest == union and all((ROOT / m).is_file() for m in manifest)


def test_the_check_names_a_module_that_is_missing():
    manifest = set(image.load())
    dropped = sorted(manifest)[10]
    assert {dropped} == ({dropped} | manifest) - (manifest - {dropped})


def test_the_manifest_holds_no_test_evaluation_or_experimental_code_and_names_the_optional_features():
    manifest = image.load()
    assert manifest == sorted(manifest) and len(manifest) == len(set(manifest))
    assert not [m for m in manifest if "/tests/" in m or "prereqai_eval" in m or m.startswith("frontend/")]
    assert "backend/main.py" in manifest and "backend/api/recovery_decision_routes.py" in manifest and "backend/tutor/gemini_tutor_provider.py" in manifest
    assert any(m.startswith("backend/agent_task_recovery") for m in manifest) and "backend/ingestion/isolated_parse.py" in manifest and "backend/learner_profile.py" in manifest


def test_the_image_leaves_out_the_code_the_product_does_not_load():
    # Until the December 2026 cleanup the tree held ~2,600 modules no entry point loaded, and this test required the image to ship under a quarter of the files.
    # Those modules are deleted now, so what the image still leaves out is the evaluation harness and the CI and release tooling.
    sizes = image.sizes()
    assert sizes["shipped_files"] < sizes["all_files"] and sizes["shipped_py_bytes"] < sizes["all_py_bytes"], sizes
    assert not any(str(f).startswith(("backend/prereqai_eval/", "backend/ci_shards.py", "backend/release_check.py")) for f in image.files()), sizes


def test_the_staged_tree_has_the_page_and_data_files_but_no_tests_harness_or_frontend(staged):
    assert (staged / "backend/web/index.html").is_file() and (staged / "backend/prerequisites/prerequisite_graph.json").is_file()
    assert not (staged / "frontend").exists() and not (staged / "backend/tests").exists() and not (staged / "backend/prereqai_eval").exists()
    assert not list(staged.rglob("*.pdf")) and not list(staged.rglob("__pycache__"))


SMOKE = '''
import json, os, sys, tempfile
from pathlib import Path
base = Path(tempfile.mkdtemp())
for name, folder in (("PREREQAI_SESSION_DIR", "s"), ("PREREQAI_PROFILE_DIR", "p"), ("PREREQAI_JOBS_DIR", "j"), ("PREREQAI_SLOTS_DIR", "sl"), ("PREREQAI_AUTH_DIR", "a"), ("PREREQAI_METRICS_DIR", "m")):
    os.environ[name] = str(base / folder)
(base / "p").mkdir(mode=0o700)
from fastapi.testclient import TestClient
import backend
from backend.main import app
assert str(Path(backend.__path__[0]).resolve()).startswith(sys.argv[1]), backend.__path__
c = TestClient(app, base_url="http://127.0.0.1:8000")
body = c.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", Path(sys.argv[2]).read_bytes(), "application/pdf")}).json()
sid = body["session_id"]
codes = {u: c.get(f"/api/session/{sid}{u}").status_code for u in ("", "/plan", "/evidence", "/calendar", "/reading-list", "/quiz/question", "/diagnostic/question", "/adaptive-plan", "/paper-quiz")}
from backend.session import session_manager
session_manager.sessions.clear()
codes["restored"] = c.get(f"/api/session/{sid}").status_code
codes["profile"] = c.patch("/api/profiles/p", json={"add_known": ["Calculus"]}).status_code
codes["profile_view"] = c.get("/api/profiles/p").status_code
codes["review"] = c.get("/api/review").status_code
codes["page"] = c.get("/").status_code
codes["metrics"] = c.get("/metrics").status_code
codes["recovery"] = c.get("/api/tasks/recovery-decision/readiness").status_code
print("RESULT=" + json.dumps({"status": body["status"], "codes": codes}))
'''


def run_smoke(staged, pdf, **env):
    base = {k: v for k, v in os.environ.items() if k not in ("PREREQAI_ENABLE_RECOVERY_API", "PYTHONPATH")}
    run = subprocess.run([sys.executable, "-c", SMOKE, str(staged), str(pdf)], cwd=staged, env={**base, "PYTHONPATH": str(staged), "PYTHONDONTWRITEBYTECODE": "1", **env}, capture_output=True, text=True, timeout=600)
    line = next((x for x in run.stdout.splitlines() if x.startswith("RESULT=")), None)
    assert line, run.stderr[-1500:]
    return json.loads(line[7:])


@pytest.mark.parametrize("paper", ["backend/prereqai_eval/benchmark/pdfs/mixtral.pdf", "backend/prereqai_eval/heldout/pdfs/constitutional-ai.pdf", "examples/prerequisites/sample-paper.pdf"])
def test_a_real_workflow_runs_from_the_staged_tree_alone(staged, paper):
    result = run_smoke(staged, ROOT / paper)
    codes = result["codes"]
    assert result["status"] == "success" and all(code == 200 for key, code in codes.items() if key != "recovery"), codes
    assert codes["recovery"] == 404  # off by default


def test_the_recovery_api_still_works_from_the_staged_tree_when_enabled(staged):
    result = run_smoke(staged, ROOT / "examples/prerequisites/sample-paper.pdf", PREREQAI_ENABLE_RECOVERY_API="1")
    assert result["codes"]["recovery"] == 200


def test_the_cli_runs_from_the_staged_tree(staged):
    env = {**os.environ, "PYTHONPATH": str(staged), "PYTHONDONTWRITEBYTECODE": "1"}
    run = subprocess.run([sys.executable, "-m", "backend.cli", "prerequisites", "analyze", str(ROOT / "examples/prerequisites/sample-paper.pdf")], cwd=staged, env=env, capture_output=True, text=True, timeout=300)
    assert run.returncode == 0 and "prerequisites" in run.stdout, run.stderr[-800:]


def test_the_dockerfile_builds_the_runtime_from_the_staged_modules_only():
    lines = [line.strip() for line in DOCKERFILE.splitlines() if line.strip() and not line.strip().startswith("#")]
    assert any(line.startswith("RUN python -m backend.runtime_image stage") for line in lines)
    runtime = lines[max(i for i, line in enumerate(lines) if line.startswith("FROM ")):]
    assert "COPY --from=stage /stage/backend ./backend" in runtime
    assert not any(line.startswith("COPY backend") or line.startswith("COPY frontend") for line in runtime)  # neither the whole backend nor the unused frontend package reaches the image
    assert not [line for line in lines if "frontend" in line]


def test_the_stager_refuses_nothing_it_needs_and_is_deterministic(tmp_path):
    assert image.files() == image.files() and image.stage(tmp_path) == len(image.files())
    assert image.main(["bogus"]) == 2
