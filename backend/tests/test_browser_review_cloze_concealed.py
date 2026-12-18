"""The review list in the page does not name a fill-in-the-blank question's concept (18 Dec audit task 2)."""
from datetime import timedelta

import pytest

from backend import learner_profile, spaced_review
from backend.tests.test_browser_web_workflow import _launch, analyse, browser  # noqa: F401  (the shared Chromium fixture)

pytestmark = pytest.mark.browser


@pytest.fixture
def server(tmp_path):
    process, url = _launch(tmp_path / "sessions", PREREQAI_PROFILE_DIR=str(tmp_path / "profiles"))
    yield url, tmp_path
    process.terminate()
    process.wait(timeout=10)


def test_a_due_cloze_is_listed_without_its_concept_and_a_concept_question_with_it(browser, server):
    url, tmp = server
    (tmp / "profiles").mkdir(exist_ok=True)
    path = tmp / "profiles" / "default.json"
    past = spaced_review.stamp(spaced_review.now() - timedelta(days=2))
    base = {"attempts": 1, "knew": 0, "missed": 1, "streak": 0, "last_outcome": "missed", "first_seen": past, "last_seen": past, "interval_hours": 12, "due": past}
    item = {"kind": "cloze", "prompt": "The ____ turns scores into probabilities.", "answer": "softmax", "quotation": "The softmax turns scores into probabilities.", "section": "2 Method", "paper": "A paper",
            "aliases": [], "page_number": 1}
    learner_profile.save(path, [], [], {"Attention:1": {**base, "concept": "Attention"}, "paper~p-1:1": {**base, "concept": "Softmax", "paper_item": item}})
    context = browser.new_context(viewport={"width": 1100, "height": 1800}, bypass_csp=True)
    page = context.new_page()
    page.goto(url)
    analyse(page)
    page.click("#reviewBtn")
    page.wait_for_selector("#reviewList button:has-text('Answer it')")
    text = page.inner_text("#reviewList")
    assert "Fill-in-the-blank question (paper~p-1:1)" in text and "Attention (Attention:1)" in text
    assert "Softmax" not in text and "Practise Softmax" not in text
    context.close()
