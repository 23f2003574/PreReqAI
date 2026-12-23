"""The README quickstart works from a fresh checkout: the bundled sample paper
analyses successfully through the documented CLI command (the HTTP endpoint is
covered end to end by test_prereqai_entrypoint_smoke.py)."""
import json
from pathlib import Path

from backend.cli import EXIT_OK, main

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "examples" / "prerequisites" / "sample-paper.pdf"


def test_readme_quickstart_uses_the_bundled_sample_paper():
    readme = (ROOT / "README.md").read_text()
    assert "python -m backend.cli prerequisites analyze examples/prerequisites/sample-paper.pdf" in readme
    assert SAMPLE.is_file()


def test_quickstart_cli_first_run_succeeds_with_the_documented_output(capsys):
    assert main(["prerequisites", "analyze", str(SAMPLE)]) == EXIT_OK
    assert capsys.readouterr().out.startswith("Analysed 'Attention Is All You Need (PreReqAI sample paper)'")

    assert main(["prerequisites", "analyze", str(SAMPLE), "--json"]) == EXIT_OK
    outcome = json.loads(capsys.readouterr().out)
    assert outcome["status"] == "success" and outcome["report"]["concepts"]


def test_committed_sample_paper_matches_its_generator():
    import importlib.util

    spec = importlib.util.spec_from_file_location("make_sample_paper", SAMPLE.with_name("make_sample_paper.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    # Compare content, not bytes: PDF bytes vary across the PyMuPDF versions
    # requirements.txt allows, so a byte check would fail in a fresh environment.
    import pymupdf

    def content(data):
        with pymupdf.open(stream=data, filetype="pdf") as document:
            return document.page_count, [page.get_text() for page in document], document.metadata["title"]

    assert content(module.build()) == content(SAMPLE.read_bytes()), \
        "run: python examples/prerequisites/make_sample_paper.py"


def test_human_summary_shows_the_study_plan_and_counts_only_unsatisfied_prerequisites(capsys):
    assert main(["prerequisites", "analyze", str(SAMPLE), "--json"]) == EXIT_OK
    report = json.loads(capsys.readouterr().out)["report"]
    assert main(["prerequisites", "analyze", str(SAMPLE)]) == EXIT_OK
    lines = capsys.readouterr().out.splitlines()

    missing = [item["concept"] for item in report["missing_prerequisites"] if not item["satisfied"]]
    covered = len(report["missing_prerequisites"]) - len(missing)
    assert covered > 0  # the sample paper covers one prerequisite itself
    assert f"  concepts: {len(report['concepts'])}  prerequisites: {len(report['prerequisites'])}  " \
           f"missing: {len(missing)} ({covered} covered in the paper)" in lines
    plan = [line for line in lines if line.startswith("  study plan: ")]
    assert len(plan) == 1 and all(f"{step['concept']} ({step['estimated_hours']}h)" in plan[0]
                                  for step in report["learning_plan"])
    assert {step["concept"] for step in report["learning_plan"]} <= set(missing)  # the plan covers what is missing


def test_readme_documented_limit_flags_work_and_exceeding_them_exits_123(capsys):
    assert "prerequisites analyze my-paper.pdf --max-file-mb 20 --max-seconds 60" in (ROOT / "docs" / "usage.md").read_text()
    assert main(["prerequisites", "analyze", str(SAMPLE), "--max-file-mb", "20", "--max-seconds", "60"]) == EXIT_OK
    capsys.readouterr()
    assert main(["prerequisites", "analyze", str(SAMPLE), "--max-file-mb", "0.0001"]) == 123


def test_cli_and_api_report_the_same_single_version(capsys):
    import pytest
    from backend.main import app
    from backend.version import __version__

    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == f"PreReqAI {__version__}"
    assert app.version == __version__


def test_missing_dependency_gives_a_clean_error_not_a_traceback(monkeypatch, capsys):
    import sys

    for name in [n for n in sys.modules if n == "backend.platform" or n.startswith("backend.platform.")]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setitem(sys.modules, "pymupdf", None)  # makes `import pymupdf` raise ModuleNotFoundError

    assert main(["prerequisites", "analyze", str(SAMPLE)]) == 1
    err = capsys.readouterr().err
    assert "required package 'pymupdf' is not installed" in err
    assert "pip install -r requirements.txt" in err


def test_readme_http_contract_matches_the_endpoints():
    from fastapi.testclient import TestClient

    from backend.main import app

    client = TestClient(app)
    with SAMPLE.open("rb") as pdf:
        ok = client.post("/api/prerequisites/analyze", files={"paper": ("s.pdf", pdf, "application/pdf")})
    assert ok.status_code == 200 and {"status", "session_id", "report", "timings", "warnings"} <= set(ok.json())
    bad = client.post("/api/prerequisites/analyze", files={"paper": ("x.pdf", b"not a pdf", "application/pdf")})
    assert bad.status_code == 400 and bad.json()["status"] == "failure"
    assert client.post("/api/prerequisites/analyze").status_code == 422

    sid = ok.json()["session_id"]
    assert client.get(f"/api/session/{sid}").status_code == 200
    assert client.get("/api/session/nope").status_code == 404
    assert client.post(f"/api/session/{sid}/question", json={"question": "What is attention?"}).status_code == 200
    assert client.post(f"/api/session/{sid}/question", json={"question": " "}).status_code == 422
    assert client.post("/api/session/nope/question", json={"question": "q"}).status_code == 404


def test_example_workflow_analyse_then_ask_a_question():
    from fastapi.testclient import TestClient

    from backend.main import app

    client = TestClient(app)
    with SAMPLE.open("rb") as pdf:
        sid = client.post("/api/prerequisites/analyze", files={"paper": ("s.pdf", pdf, "application/pdf")}).json()["session_id"]
    reply = client.post(f"/api/session/{sid}/question", json={"question": "What is attention?"}).json()
    assert reply["status"] == "success" and reply["responses"]
    assert reply["responses"][0]["supporting_concepts"] == ["Attention"]
    assert "Attention:" in reply["responses"][0]["answer"]  # built-in definition, not the bare placeholder


def test_unsupported_paper_type_gets_an_actionable_hint_and_keeps_its_cause(tmp_path, capsys):
    text_file = tmp_path / "notes.txt"
    text_file.write_text("not a paper")

    assert main(["prerequisites", "analyze", str(text_file), "--json"]) == 1
    outcome = json.loads(capsys.readouterr().out)
    assert outcome["status"] == "failure" and outcome["stage"] == "analysis"
    assert outcome["error"]["type"] == "ValueError" and "Unsupported research source" in outcome["error"]["message"]  # cause kept
    assert "must be a PDF file" in outcome["hint"] and "Upload a text-based" not in outcome["hint"]


def test_public_entry_points_import_and_work_from_a_clean_process(tmp_path):
    """A fresh interpreter in another directory (only the repo root on PYTHONPATH) can import the
    documented entry points and run the library call the CLI and API are both built on."""
    import os
    import subprocess
    import sys

    probe = (
        "from backend.main import app\n"
        "from backend.cli import main\n"
        "from backend.version import __version__\n"
        "from backend.platform import AnalysisLimits, PreReqAIPlatform, platform\n"
        "assert callable(main) and callable(platform.analyze) and isinstance(platform, PreReqAIPlatform)\n"
        "assert app.version == __version__ and app.title == 'PreReqAI'\n"
        f"outcome = platform.analyze({str(SAMPLE)!r}, limits=AnalysisLimits(max_seconds=60))\n"
        "assert outcome['status'] == 'success' and outcome['session_id'] and outcome['report']['concepts']\n"
        "print('ok')\n"
    )
    result = subprocess.run([sys.executable, "-c", probe], cwd=tmp_path, capture_output=True, text=True, timeout=120,
                            env={**os.environ, "PYTHONPATH": str(ROOT)})
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "ok"


def test_the_documented_question_behaves_as_the_examples_readme_describes():
    """examples/prerequisites/README.md asks "What is attention?" and describes the reply; keep the two in step."""
    from starlette.testclient import TestClient

    from backend.main import app

    guide = (ROOT / "examples/prerequisites/README.md").read_text()
    assert '"question": "What is attention?"' in guide and "built-in definition" in guide
    client = TestClient(app)
    with open(ROOT / "examples/prerequisites/sample-paper.pdf", "rb") as handle:
        sid = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]
    body = client.post(f"/api/session/{sid}/question", json={"question": "What is attention?"}).json()
    assert body["status"] == "success" and body["warnings"]
    assert body["responses"][0]["answer"].startswith("Attention: A mechanism that allows a model to focus")
    assert body["responses"][0]["supporting_concepts"] == ["Attention"]
    assert "A tutoring model has not yet been configured." in guide  # the placeholder case is still documented
    unrelated = client.post(f"/api/session/{sid}/question", json={"question": "hello"}).json()
    assert unrelated["responses"][0]["answer"].startswith("I could not find a passage in this paper")  # declined: no passage of the paper matches

    readme = (ROOT / "docs" / "usage.md").read_text()
    assert 'prerequisites ask paper.pdf "What is attention?"' in readme and "built-in definition" in readme
