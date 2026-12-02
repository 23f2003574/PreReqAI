"""The six licensed real papers of the repository (benchmark/pdfs and heldout/pdfs) through a REAL server process: uvicorn on a free port, token authentication, a multipart upload per paper over HTTP. Offline (the PDFs are in the
repository; nothing is downloaded), so it runs in CI on every push. It checks what must hold for any analysed paper: a success envelope, the report's parts, every quoted passage an exact quotation of its page, bounded time and memory,
and a server that is still alive and healthy afterwards. It does NOT check that the prerequisites are right (that needs human-reviewed labels); the live arXiv run (real-paper-live.yml, manual) stays separate."""
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = [pytest.mark.prereqai, pytest.mark.usefixtures("hang_guard")]
ROOT = Path(__file__).resolve().parents[2]
EVAL = ROOT / "backend" / "prereqai_eval"
TOKEN = "real-paper-ci-token"
SECONDS_PER_PAPER, MEMORY_MB = 120.0, 1500
MANIFESTS = (EVAL / "benchmark" / "manifest.json", EVAL / "heldout" / "manifest.json")


def licensed_pdfs(manifests=MANIFESTS):
    """{paper id: Path} of every manifest entry that has a PDF. Raises AssertionError naming the problem when a listed PDF is missing, its hash differs from the manifest or its licence is not verified: a paper never silently drops out."""
    found = {}
    for manifest in manifests:
        for paper in json.loads(Path(manifest).read_text(encoding="utf-8"))["papers"]:
            entry = paper.get("pdf")
            if not entry:
                continue  # listed without a PDF (the arXiv non-exclusive licence does not allow redistributing it): not part of this check
            path = Path(manifest).parent / entry["path"]
            assert path.is_file(), f"{paper['id']}: the PDF {entry['path']} listed in {Path(manifest).name} is missing"
            assert hashlib.sha256(path.read_bytes()).hexdigest() == entry["sha256"], f"{paper['id']}: {entry['path']} does not match the sha256 in {Path(manifest).name}"
            assert paper["license"]["status"] == "verified" and paper["license"]["spdx"], f"{paper['id']}: its redistribution licence is not verified"
            found[paper["id"]] = path
    return found


def _plain(text):
    """Letters and digits only, lower case: the comparison ignores case, spaces, punctuation and line breaks, as the retrieval benchmark's own quotation check does (prereqai_eval/retrieval_real.key)."""
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _pages_as_analysed(pdf):
    """{page number: plain text} of the paper as PreReqAI reads it (ligatures repaired, headers removed): the text a quotation must come from, read in this process by the same pipeline the server runs."""
    from backend.pipeline import ResearchPaperPipeline

    result = ResearchPaperPipeline().run(str(pdf))
    paper = getattr(result, "paper", result)
    return {page.page_number: _plain(page.text) for page in paper.pages}


def _free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _peak_memory_mb(pid):
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmHWM:"):
                return int(line.split()[1]) / 1024
    except OSError:
        pass
    return None  # no /proc (macOS, Windows): the memory bound is checked where it can be


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    import requests

    base = tmp_path_factory.mktemp("real-server")
    port = _free_port()
    env = {**os.environ, "PREREQAI_API_TOKEN": TOKEN, "PREREQAI_SESSION_DIR": str(base / "s"), "PREREQAI_JOBS_DIR": str(base / "j"), "PREREQAI_SLOTS_DIR": str(base / "sl"), "PREREQAI_AUTH_DIR": str(base / "a"),
           "PREREQAI_RATE_DIR": str(base / "r"), "PREREQAI_METRICS_DIR": str(base / "m"), "PREREQAI_ANALYSIS_CACHE_DIR": str(base / "c")}
    process = subprocess.Popen([sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    url = f"http://127.0.0.1:{port}"
    for _ in range(120):
        try:
            if requests.get(url + "/health", timeout=2).status_code == 200:
                break
        except requests.RequestException:
            time.sleep(0.5)
    else:
        process.kill()
        pytest.fail("the server did not start: " + process.stderr.read().decode()[-500:])
    yield {"url": url, "process": process, "headers": {"Authorization": f"Bearer {TOKEN}"}}
    process.terminate()
    try:
        process.wait(timeout=15)
    except subprocess.TimeoutExpired:
        process.kill()


def test_every_listed_pdf_is_present_matches_its_hash_and_has_a_verified_licence():
    pdfs = licensed_pdfs()
    assert set(pdfs) == {"chain-of-thought", "dpo", "mixtral", "constitutional-ai", "gqa", "mistral-7b"}


def test_a_missing_or_altered_pdf_fails_loudly_and_does_not_drop_out(tmp_path):
    manifest = json.loads(MANIFESTS[0].read_text(encoding="utf-8"))
    listed = next(p for p in manifest["papers"] if p.get("pdf"))
    (tmp_path / "pdfs").mkdir()
    broken = tmp_path / "manifest.json"
    broken.write_text(json.dumps({**manifest, "papers": [listed]}))
    with pytest.raises(AssertionError, match="is missing"):
        licensed_pdfs([broken])
    (tmp_path / listed["pdf"]["path"]).write_bytes(b"%PDF-1.4 not the paper")
    with pytest.raises(AssertionError, match="does not match the sha256"):
        licensed_pdfs([broken])
    unlicensed = {**listed, "license": {"status": "unverified"}}
    (tmp_path / "manifest2.json").write_text(json.dumps({**manifest, "papers": [unlicensed]}))
    (tmp_path / listed["pdf"]["path"]).write_bytes((MANIFESTS[0].parent / listed["pdf"]["path"]).read_bytes())
    with pytest.raises(AssertionError, match="licence is not verified"):
        licensed_pdfs([tmp_path / "manifest2.json"])


def test_the_server_refuses_an_upload_without_the_token(server):
    import requests

    pdf = next(iter(licensed_pdfs().values()))
    with open(pdf, "rb") as handle:
        response = requests.post(server["url"] + "/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}, timeout=30)
    assert response.status_code == 401 and "status" in response.json()


@pytest.mark.parametrize("paper_id", sorted(licensed_pdfs()))
def test_a_real_paper_is_analysed_over_http_with_a_sound_report_and_exact_quotations(server, paper_id):
    import requests

    pdf = licensed_pdfs()[paper_id]
    started = time.time()
    with open(pdf, "rb") as handle:
        response = requests.post(server["url"] + "/api/prerequisites/analyze", files={"paper": (f"{paper_id}.pdf", handle, "application/pdf")}, headers=server["headers"], timeout=SECONDS_PER_PAPER)
    elapsed = time.time() - started
    assert response.status_code == 200, response.text[:500]
    body = response.json()
    assert body["status"] == "success" and body["session_id"] and elapsed < SECONDS_PER_PAPER, (paper_id, elapsed)
    report = body["report"]
    assert len(report["concepts"]) >= 4 and report["prerequisites"] and report["concept_evidence"] and report["learning_plan"] and report["statistics"], paper_id
    pages = _pages_as_analysed(pdf)
    checked = 0
    for evidence in report["concept_evidence"]:
        for passage in evidence["passages"]:
            quoted = _plain(passage["sentence"])
            assert quoted and quoted in pages[passage["page_number"]], (paper_id, passage["sentence"][:80])
            checked += 1
    assert checked >= 10, f"{paper_id}: only {checked} quoted passages to check"
    stored = requests.get(server["url"] + f"/api/session/{body['session_id']}", headers=server["headers"], timeout=30)
    assert stored.status_code == 200  # the analysis is retrievable as the session it created


def test_the_server_is_still_alive_healthy_and_within_its_memory_bound_after_every_paper(server):
    import requests

    assert server["process"].poll() is None, "the server process exited: " + server["process"].stderr.read().decode()[-500:]
    assert requests.get(server["url"] + "/health", timeout=10).json()["status"] == "ok"
    assert requests.get(server["url"] + "/ready", headers=server["headers"], timeout=10).json()["status"] == "ready"
    peak = _peak_memory_mb(server["process"].pid)
    assert peak is None or peak < MEMORY_MB, f"the server's peak memory was {peak:.0f} MB (bound {MEMORY_MB} MB)"
