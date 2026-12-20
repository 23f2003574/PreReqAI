"""A scanned PDF that this server cannot OCR is refused with the reason OCR could not run and what to do about it, not with a hint that reads as if the file were merely unreadable; a stopped or absent text layer keeps its own wording."""
import shutil
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.platform.prereqai_platform import _unreadable_hint

pytestmark = pytest.mark.prereqai


def _page(**kw):
    return SimpleNamespace(**{"ocr_error": "", "ocr_stopped": False, **kw})


def test_an_engine_that_cannot_run_is_named_with_its_reason_and_a_remedy():
    hint = _unreadable_hint([_page(ocr_error="OCR could not run: Tesseract is not installed")])
    assert "could not run OCR" in hint and "Tesseract is not installed" in hint and "PREREQAI_OCR_LANGS" in hint


def test_the_time_limit_and_a_missing_text_layer_keep_their_own_wording():
    assert _unreadable_hint([_page(ocr_error="OCR stopped: time", ocr_stopped=True)]).startswith("OCR stopped at the time limit")
    assert "font-encoded without a text layer" in _unreadable_hint([_page()])
    assert "font-encoded without a text layer" in _unreadable_hint([])


def test_several_pages_with_one_reason_report_it_once():
    hint = _unreadable_hint([_page(ocr_error="engine missing"), _page(ocr_error="engine missing")])
    assert hint.count("engine missing") == 1


@pytest.mark.skipif(shutil.which("tesseract") is not None, reason="this server has Tesseract, so the scan is recognised instead of refused")
def test_an_image_only_upload_is_refused_with_the_ocr_reason(tmp_path, monkeypatch):
    import fitz

    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path))
    document = fitz.open()
    page = document.new_page()
    pixmap = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 200, 200), False)
    pixmap.set_rect(pixmap.irect, (200, 10, 10))
    page.insert_image(page.rect, pixmap=pixmap)
    response = TestClient(app, base_url="http://localhost").post("/api/prerequisites/analyze", files={"paper": ("scan.pdf", document.tobytes(), "application/pdf")})
    body = response.json()
    assert response.status_code == 400 and "No readable text" in body["detail"]
    assert "could not run OCR" in body["hint"] and "Tesseract" in body["hint"]
