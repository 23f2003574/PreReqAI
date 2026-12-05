"""Real-browser test of the blind review page: evidence passages are shown, the AI label is not, and a keyed decision is recorded with its provenance."""
import threading

import pytest

pytest.importorskip("playwright.sync_api")
from backend.prereqai_eval import review, review_app  # noqa: E402
from backend.tests.test_browser_web_workflow import browser  # noqa: E402,F401

pytestmark = pytest.mark.browser


def test_the_review_page_shows_the_evidence_hides_the_ai_label_and_records_a_keyed_decision(browser, tmp_path):  # noqa: F811
    server, _ = review_app.make_server("prerequisites", folder=tmp_path)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        key = review.issue_key("Ada Reviewer", tmp_path)
        page = browser.new_context(viewport={"width": 1100, "height": 1600}, bypass_csp=True).new_page()
        page.goto(f"http://127.0.0.1:{server.server_address[1]}/")
        page.wait_for_selector("fieldset")
        assert page.locator("blockquote.passage").count() >= 1 and "paper text, page" in page.inner_text(".src")
        assert "ai_label" not in page.content() and "ai_label" not in page.inner_text("body")
        first = page.locator("fieldset").first
        legend = first.locator("legend").inner_text()
        first.locator("input[type=radio]").first.check()
        page.fill("#name", "Ada Reviewer")
        page.fill("#key", "prk-wrong")
        page.click("#send")
        page.wait_for_function("document.getElementById('msg').textContent.length > 0")
        assert "Not saved" in page.inner_text("#msg") and not (tmp_path / "prerequisites.json").exists()
        page.fill("#key", key)
        page.click("#send")
        page.wait_for_function("document.getElementById('msg').textContent.startsWith('Saved')")
        entry = review.load_store("prerequisites", tmp_path)["items"][legend]["reviews"][0]
        assert entry["kind"] == "human" and entry["blind"] is True and entry["key_id"] and key not in str(entry) and entry["source_sha256"]
        assert review.summarize("prerequisites", tmp_path)["human_reviewed"] == 0  # one reviewer is not consensus
    finally:
        server.shutdown()
        server.server_close()
