"""The custom-prerequisite journey in a real browser (19 Dec audit task 5): the page confirms a proposed prerequisite with the analysed session so the edge is verified and enters the plan; an edge confirmed earlier
without a paper is listed as not verified with a verify action that works on the open paper; an unrelated sentence is refused and the edge stays unverified. The page is clicked and the server's stored state is read back."""
import json
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from backend.tests import custom_paper_support  # noqa: E402
from backend.tests.test_browser_web_workflow import _launch, analyse, browser  # noqa: E402,F401  (the shared server launcher and Chromium fixture)

pytestmark = pytest.mark.browser


def call(url, path, body=None):
    request = urllib.request.Request(url + path, data=json.dumps(body).encode() if body is not None else None, headers={"Content-Type": "application/json"}, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        return json.loads(error.read())


@pytest.fixture
def server(tmp_path):
    process, url = _launch(tmp_path / "sessions", PREREQAI_PROFILE_DIR=str(tmp_path / "profiles"))
    call(url, "/api/custom-concepts", {"name": "Sliding Window Cache"})
    yield url, custom_paper_support.build(tmp_path / "swc.pdf")
    process.terminate()
    process.wait(timeout=10)


def open_paper(browser, url, pdf):
    context = browser.new_context(viewport={"width": 1100, "height": 2400}, bypass_csp=True)
    page = context.new_page()
    page.set_default_timeout(60000)
    page.goto(url)
    analyse(page, pdf)
    return context, page


def stored(url):
    return call(url, "/api/custom-concepts")["concepts"][0]["prerequisites"]


def test_confirming_a_proposal_on_the_page_stores_a_verified_edge_that_the_page_then_lists(browser, server):
    url, pdf = server
    context, page = open_paper(browser, url, pdf)
    card = page.locator("#customProposals .card", has_text="Sliding Window Cache needs Probability")
    assert custom_paper_support.SENTENCE in card.inner_text()
    card.get_by_role("button", name="Confirm that Sliding Window Cache needs Probability").click()
    page.wait_for_function("document.getElementById('candidateMsg').textContent.includes('now needs Probability')")
    edge = stored(url)[0]
    assert edge["verified"] is True and edge["page_number"] == 1 and edge["verified_session"]  # the page sent the analysed session, so the quote was checked against the paper
    listed = page.locator("#customEdges .card").first
    page.wait_for_function("document.querySelector('#customEdges .card h3') && document.querySelector('#customEdges .card h3').textContent.includes('(verified)')")
    assert "Sliding Window Cache needs Probability (verified)" in listed.inner_text() and listed.get_by_role("button").count() == 0
    context.close()


def test_an_edge_confirmed_without_a_paper_is_listed_unverified_and_verified_with_one_click(browser, server):
    url, pdf = server
    assert call(url, "/api/custom-concepts/prerequisites", {"concept": "Sliding Window Cache", "prerequisite": "Probability", "quote": custom_paper_support.SENTENCE})["prerequisite"]["verified"] is False
    context, page = open_paper(browser, url, pdf)
    listed = page.locator("#customEdges .card").first
    page.wait_for_function("document.querySelector('#customEdges .card h3')")
    assert "Sliding Window Cache needs Probability (not verified)" in listed.inner_text() and "no plan uses it" in listed.inner_text()
    listed.get_by_role("button", name="Verify Sliding Window Cache needs Probability against this paper").click()
    page.wait_for_function("document.getElementById('candidateMsg').textContent.includes('is verified')")
    page.wait_for_function("document.querySelector('#customEdges .card h3').textContent.includes('(verified)')")
    assert stored(url)[0]["verified"] is True and stored(url)[0]["page_number"] == 1
    context.close()


def test_an_unrelated_sentence_is_refused_when_verifying_and_the_edge_stays_unverified(browser, server):
    url, pdf = server
    call(url, "/api/custom-concepts/prerequisites", {"concept": "Sliding Window Cache", "prerequisite": "Probability", "quote": custom_paper_support.UNRELATED})
    context, page = open_paper(browser, url, pdf)
    listed = page.locator("#customEdges .card").first
    page.wait_for_function("document.querySelector('#customEdges .card h3')")
    listed.get_by_role("button", name="Verify Sliding Window Cache needs Probability against this paper").click()
    page.wait_for_function("document.getElementById('candidateMsg').textContent.includes('does not support the relationship')")
    assert stored(url)[0]["verified"] is False
    assert "(not verified)" in page.locator("#customEdges .card h3").first.inner_text()
    context.close()
