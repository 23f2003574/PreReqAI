import pymupdf
import pytest

from backend.platform.prereqai_platform import PreReqAIPlatform

pytestmark = pytest.mark.prereqai


def _outcome(tmp_path, text):
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), text)
    path = tmp_path / "p.pdf"
    doc.save(path)
    return PreReqAIPlatform().analyze(str(path))


def _warnings(tmp_path, text):
    outcome = _outcome(tmp_path, text)
    assert outcome["status"] == "success"
    return " ".join(outcome["warnings"])


def test_font_placeholder_text_is_a_failure_with_a_hint_not_a_session(tmp_path):
    for text in ("(cid:12)(cid:45) (cid:77)(cid:9)", "\ufffd\ufffd\ufffd \ufffd\ufffd"):
        outcome = _outcome(tmp_path, text)
        assert outcome["status"] == "failure" and "No readable text" in outcome["detail"] and "session_id" not in outcome and "OCR" in outcome["hint"]


def test_whitespace_only_pdf_is_a_failure_with_a_hint_not_a_session(tmp_path):
    outcome = _outcome(tmp_path, "   ")
    assert outcome["status"] == "failure" and "No readable text" in outcome["detail"] and "session_id" not in outcome and "text-based PDF" in outcome["hint"]


def test_readable_text_gets_neither_warning(tmp_path):
    warning = _warnings(tmp_path, "Attention is computed with softmax over the scores.")
    assert "unreadable" not in warning and "no extractable text" not in warning
