"""A paper PreReqAI cannot analyse says so: readiness is "not assessed" (never "Ready to Read, 100%") and a text that is not English is named, with a lower extraction confidence."""
from pathlib import Path

import pymupdf
import pytest
from starlette.testclient import TestClient

from backend import language
from backend.main import app

pytestmark = pytest.mark.prereqai
ROOT = Path(__file__).resolve().parents[2]
FRENCH = "Les réseaux de neurones profonds sont utilisés pour la classification des images et le traitement du langage naturel dans de nombreux domaines de la recherche scientifique. " * 8
CHINESE = "深度神经网络用于图像分类和自然语言处理，注意力机制是其中的关键技术。" * 20
SPANISH = "Las redes neuronales profundas se utilizan para la clasificación de imágenes y el procesamiento del lenguaje natural en muchos campos de la investigación científica. " * 8


@pytest.fixture
def client(tmp_path, monkeypatch):
    for name, folder in (("PREREQAI_SESSION_DIR", "s"), ("PREREQAI_JOBS_DIR", "j"), ("PREREQAI_SLOTS_DIR", "sl"), ("PREREQAI_AUTH_DIR", "a")):
        monkeypatch.setenv(name, str(tmp_path / folder))
    for name in ("PREREQAI_API_TOKEN", "PREREQAI_API_TOKENS", "PREREQAI_REQUIRE_AUTH"):
        monkeypatch.delenv(name, raising=False)
    return TestClient(app, base_url="http://127.0.0.1:8000")


def analyse(client, text=None, pages=1, path=None):
    if path:
        data = Path(path).read_bytes()
    else:
        document = pymupdf.open()
        for _ in range(pages):
            page = document.new_page()
            if text:
                page.insert_textbox(pymupdf.Rect(36, 36, 560, 800), text, fontname="china-s" if any(ord(c) > 0x2E80 for c in text) else "helv", fontsize=8)
        data = document.tobytes()
    response = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", data, "application/pdf")})
    assert response.status_code == 200, response.text[:300]
    return response.json()


def test_a_blank_pdf_fails_with_a_hint_and_opens_no_session(client):
    document = pymupdf.open()
    document.new_page()
    response = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", document.tobytes(), "application/pdf")})
    body = response.json()
    assert response.status_code == 400 and body["status"] == "failure" and "No readable text" in body["detail"] and body["hint"] and "session_id" not in body


def test_readable_english_without_any_concept_is_not_assessed_and_not_ready(client):
    report = analyse(client, "The market opened early today. Shoppers bought fresh bread and vegetables from the stalls near the river.")["report"]
    assert report["concepts"] == [] and report["readiness"]["status"] == "Not assessed" and report["readiness"]["ready_to_read"] is None
    assert report["readiness"]["progress_percent"] is None and report["readiness"]["reason"] == "no_concepts_detected" and report["readiness"]["total_concepts"] == 0


@pytest.mark.parametrize("text", [FRENCH, SPANISH, CHINESE])
def test_a_paper_in_another_language_is_not_assessed_and_the_language_is_disclosed(client, text):
    body = analyse(client, text)
    report = body["report"]
    assert report["readiness"]["status"] == "Not assessed" and report["readiness"]["ready_to_read"] is None
    assert any("does not look like English" in w for w in body["warnings"])
    confidence = report["extraction_confidence"]
    assert confidence["level"] == "low" and any(s["name"] == "language" and s["status"] == "poor" for s in confidence["signals"])
    assert any(w["signal"] == "language" and w["action"] for w in confidence["warnings"])


def test_a_normal_english_paper_is_unchanged(client):
    body = analyse(client, path=ROOT / "examples" / "prerequisites" / "sample-paper.pdf")
    report = body["report"]
    assert report["readiness"]["status"] == "Preparation Required" and report["readiness"]["progress_percent"] == 0 and report["readiness"]["total_concepts"] > 0
    assert any(s["name"] == "language" and s["status"] == "ok" for s in report["extraction_confidence"]["signals"])
    assert not any("does not look like English" in w for w in body["warnings"])


def test_a_paper_whose_prerequisites_are_all_known_is_still_ready(client):
    from backend.models import PaperReadiness  # noqa: F401  (the dataclass keeps its four-argument form)
    from types import SimpleNamespace

    from backend.progress.paper_readiness_engine import PaperReadinessEngine

    paper = SimpleNamespace(study_progress=[], concepts=[object()], readiness=None)
    assert PaperReadinessEngine().evaluate(paper).readiness.status == "Ready to Read"
    empty = SimpleNamespace(study_progress=[], concepts=[], readiness=None)
    assert PaperReadinessEngine().evaluate(empty).readiness.status == "Not assessed"


def test_the_language_check_knows_english_the_other_scripts_and_too_little_text():
    sample = (ROOT / "examples" / "prerequisites" / "sample-paper.pdf")
    english = " ".join(p.get_text() for p in pymupdf.open(sample))
    assert language.detect(english)["language"] == "english" and language.detect(english)["english_word_share"] >= language.ENGLISH_SHARE_OK
    for text in (FRENCH, SPANISH, CHINESE):
        assert language.detect(text)["language"] == "not_english"
    assert language.detect(CHINESE)["dominant_script"] == "cjk" and language.detect("short")["language"] == "unknown" and language.detect(None)["language"] == "unknown"
    assert language.detect("Thème réseau " * 5)["language"] == "unknown"  # too little to say


def test_english_with_some_foreign_words_stays_english():
    mixed = "We study the representation of the model and its attention, which is the basis of the architecture that we use in our work. " * 10 + "réseau de neurones " * 5
    assert language.detect(mixed)["language"] == "english"


def test_the_page_shows_not_assessed_instead_of_a_percentage():
    html = (ROOT / "backend" / "web" / "index.html").read_text(encoding="utf-8")
    assert "Not assessed (no concept of this paper was detected" in html and 'state.readiness.progress_percent === null' in html
