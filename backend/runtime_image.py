"""What the container image needs: the modules the product really loads, and a stager that copies only those.

`backend/runtime_modules.json` lists, as repository-relative file paths, every backend module loaded by the scenarios below: the server answering a full learning workflow (analysis, plan, evidence, quiz, diagnostic, review, profiles, a restart that
re-reads saved sessions, metrics), the same server with the recovery-decision API enabled, a scanned page that reaches the OCR path, the command-line commands, and the optional Gemini tutor module. `python -m backend.runtime_image manifest` recomputes
it (a test fails when a scenario loads a module the manifest lacks); `stage DEST` copies the listed modules, and the data files that sit beside them, into DEST for the Dockerfile. Tests, the evaluation harness and its PDFs, and the many packages no
scenario imports are left out. Python files only enter the image through this list, so a module that is imported only in a way no scenario exercises would be missing: add a scenario for it.

The module itself uses the standard library only, so the Dockerfile can run it before anything is installed."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = Path(__file__).with_name("runtime_modules.json")
EXCLUDED_DIRS = {"tests", "prereqai_eval", "__pycache__", "docs"}
DATA_SUFFIXES = {".json", ".html", ".txt", ".md", ".css", ".js", ".csv", ".yaml", ".yml", ".ttf"}
LOADED = ("import json, sys\n"
          "print('MODULES=' + json.dumps(sorted({str(__import__('pathlib').Path(m.__file__).resolve().relative_to(ROOT)) for m in list(sys.modules.values()) if getattr(m, '__file__', None) and str(__import__('pathlib').Path(m.__file__).resolve()).startswith(str(ROOT / 'backend'))})))\n")

SERVER = '''
import os, sys, tempfile
from pathlib import Path
ROOT = Path(os.environ["PREREQAI_ROOT"])
base = Path(tempfile.mkdtemp())
for name, folder in (("PREREQAI_SESSION_DIR", "s"), ("PREREQAI_PROFILE_DIR", "p"), ("PREREQAI_JOBS_DIR", "j"), ("PREREQAI_SLOTS_DIR", "sl"), ("PREREQAI_AUTH_DIR", "a"), ("PREREQAI_METRICS_DIR", "m"), ("PREREQAI_RATE_DIR", "r"), ("PREREQAI_ANALYSIS_CACHE_DIR", "c")):
    os.environ[name] = str(base / folder)
(base / "p").mkdir(mode=0o700)
os.environ["PREREQAI_ENABLE_RECOVERY_API"] = os.environ.get("SCENARIO_RECOVERY", "")
from fastapi.testclient import TestClient
from backend.main import app
from backend import principal
c = TestClient(app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False)
pdf = (ROOT / "examples/prerequisites/sample-paper.pdf").read_bytes()
real = (ROOT / "backend/prereqai_eval/benchmark/pdfs/dpo.pdf")
body = c.post("/api/prerequisites/analyze", files={"paper": ("s.pdf", real.read_bytes() if real.exists() else pdf, "application/pdf")}).json()
sid = body.get("session_id")
c.post("/api/prerequisites/analyze", files={"paper": ("s.pdf", pdf, "application/pdf")}, headers={"Prefer": "respond-async"})
for u in ("", "/plan", "/evidence", "/calendar", "/calendar.ics", "/reading-list", "/quiz/question", "/diagnostic/question", "/adaptive-plan", "/adaptive-plan/assessment", "/paper-quiz", "/quiz/progress"):
    c.get(f"/api/session/{sid}{u}")
c.post(f"/api/session/{sid}/question", json={"question": "What is attention?"})
c.post(f"/api/session/{sid}/quiz/reveal", json={"question_id": "Softmax:1"})
c.post(f"/api/session/{sid}/paper-quiz/answer", json={})
c.post(f"/api/session/{sid}/diagnostic/answer", json={})
c.post(f"/api/session/{sid}/plan-start", json={})
c.patch("/api/profiles/p", json={"add_known": ["Calculus"], "add_studied": ["Probability"]})
c.post("/api/custom-concepts", json={"name": "Rolling buffer cache", "aliases": [], "definition": "x"})
for u in ("/api/profiles", "/api/profiles/p", "/api/profiles/p/export", "/api/review", "/api/review/question", "/api/review/schedule", "/api/session", "/api/me/export", "/health", "/ready", "/metrics", "/", "/openapi.json", "/docs",
          "/api/custom-concepts", "/api/tasks/recovery-decision/readiness"):
    c.get(u)
c.post("/api/review/grade", json={}); c.post("/api/review/answer", json={})
c.post(f"/api/prerequisites/sessions/{sid}/known", params={"concept": "calculus"}); c.post(f"/api/prerequisites/sessions/{sid}/studied", params={"concept": "calculus"})
from backend.session import session_manager
session_manager.sessions.clear()  # a restart: the saved session is decoded from its file
c.get(f"/api/session/{sid}"); c.get(f"/api/session/{sid}/plan")
c.delete(f"/api/session/{sid}")
c.delete("/api/me/data?confirm=true")
'''
OCR = '''
import os, sys, tempfile
import pymupdf
base = tempfile.mkdtemp()
for name in ("PREREQAI_SESSION_DIR", "PREREQAI_JOBS_DIR", "PREREQAI_SLOTS_DIR", "PREREQAI_AUTH_DIR", "PREREQAI_METRICS_DIR"):
    os.environ[name] = os.path.join(base, name)
from fastapi.testclient import TestClient
from backend.main import app
source = pymupdf.open(); page = source.new_page(); page.insert_text((72, 100), "Attention is all you need", fontsize=30)
pix = page.get_pixmap(dpi=100); scan = pymupdf.open(); target = scan.new_page(); target.insert_image(target.rect, pixmap=pix)
TestClient(app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False).post("/api/prerequisites/analyze", files={"paper": ("scan.pdf", scan.tobytes(), "application/pdf")})
import backend.tutor.gemini_tutor_provider  # the optional tutor: its SDK is imported by name when it is first used
'''
CLI = '''
import os, sys, tempfile
from pathlib import Path
ROOT = Path(os.environ["PREREQAI_ROOT"])
base = tempfile.mkdtemp()
os.environ["PREREQAI_SESSION_DIR"] = os.path.join(base, "s")
os.chdir(ROOT)
from backend import cli
pdf = "examples/prerequisites/sample-paper.pdf"
for argv in (["--version"], ["--help"], ["prerequisites", "analyze", pdf, "--tree", "--resources", "--plan-file", os.path.join(base, "plan.md")], ["prerequisites", "analyze", pdf, "--resume", os.path.join(base, "plan.md")],
             ["prerequisites", "ask", pdf, "What is attention?"], ["api-generation", "generate", "--draft", "examples/api-generation/draft.json", "--output-dir", os.path.join(base, "g")],
             ["api-generation", "check", os.path.join(base, "g")], ["recovery-decision", "readiness"]):
    try:
        cli.main(argv)
    except SystemExit:
        pass
'''


def _run(script, **env):
    full = {**os.environ, "PREREQAI_ROOT": str(ROOT), "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1", **env}
    code = f"ROOT = __import__('pathlib').Path({str(ROOT)!r})\n{script}\n{LOADED}"
    run = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=full, capture_output=True, text=True, timeout=900)
    for line in run.stdout.splitlines():
        if line.startswith("MODULES="):
            return set(json.loads(line[len("MODULES="):]))
    raise RuntimeError(f"a scenario did not finish (exit {run.returncode}): {run.stderr[-800:]}")


def scenarios():
    """{name: set of repository-relative module paths it loaded}."""
    return {"server": _run(SERVER), "server+recovery": _run(SERVER, SCENARIO_RECOVERY="1"), "ocr+gemini": _run(OCR), "cli": _run(CLI)}


def compute():
    found = set()
    for modules in scenarios().values():
        found |= modules
    return sorted(found)


def load():
    return json.loads(MANIFEST.read_text(encoding="utf-8"))["modules"]


def write():
    MANIFEST.write_text(json.dumps({"format": "prereqai-runtime-modules", "note": "Generated by `python -m backend.runtime_image manifest`; do not edit by hand.", "modules": compute()}, indent=0) + "\n", encoding="utf-8")


def _data_files(root):
    """Every data file of the backend tree (the page, the prerequisite graph...): none is Python, so no scenario 'imports' it; the evaluation harness, tests and documentation are excluded."""
    for path in sorted((root / "backend").rglob("*")):
        if path.is_file() and path.suffix in DATA_SUFFIXES and path.name != "README.md" and not set(path.relative_to(root).parts) & EXCLUDED_DIRS:
            yield path


def files(root=ROOT):
    """The repository-relative paths the image ships: the listed modules and the backend's data files (not tests, not the evaluation harness)."""
    modules = [root / m for m in load()]
    return sorted({p.relative_to(root) for p in [*modules, *_data_files(root)]})


def stage(dest, root=ROOT):
    """Copies files() into `dest` (keeping their paths) and returns how many files were copied."""
    count = 0
    for relative in files(root):
        target = Path(dest) / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / relative, target)
        count += 1
    return count


def sizes(root=ROOT):
    """{"all_files", "all_bytes", "all_py_bytes", "shipped_files", "shipped_bytes", "shipped_py_bytes"} of the backend tree without tests: everything under backend/ versus what stage() copies."""
    everything = [p for p in (root / "backend").rglob("*") if p.is_file() and "tests" not in p.parts and "__pycache__" not in p.parts]
    shipped = [root / f for f in files(root)]
    size = lambda items, py=False: sum(p.stat().st_size for p in items if not py or p.suffix == ".py")  # noqa: E731
    return {"all_files": len(everything), "all_bytes": size(everything), "all_py_bytes": size(everything, True), "shipped_files": len(shipped), "shipped_bytes": size(shipped), "shipped_py_bytes": size(shipped, True)}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["manifest"]:
        write()
        print(f"{len(load())} modules")
        return 0
    if len(argv) == 2 and argv[0] == "stage":
        print(f"{stage(argv[1])} files staged")
        return 0
    if argv[:1] == ["sizes"]:
        print(json.dumps(sizes(), indent=1))
        return 0
    print("usage: python -m backend.runtime_image manifest | stage DEST | sizes", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
