"""The first-time tour in a real browser: it opens on every visit until it is skipped or finished once, and "Take the tour" always brings it back."""
import pytest

pytest.importorskip("playwright.sync_api")
from backend.tests.test_browser_web_workflow import analyse, browser, server  # noqa: E402,F401  (the module's real-server launcher and fixtures)

pytestmark = pytest.mark.prereqai


@pytest.fixture
def visitor(browser, server):  # noqa: F811
    context = browser.untoured_context(viewport={"width": 1100, "height": 900}, bypass_csp=True)
    page = context.new_page()
    page.set_default_timeout(15000)
    page.goto(server)
    yield page
    context.close()


def test_the_tour_opens_on_every_visit_until_it_is_skipped_once(visitor):
    page = visitor
    for _ in range(2):
        assert page.is_visible("#tour") and "Welcome" in page.inner_text("#tourTitle")
        page.reload()
    page.click("#tourNext")
    page.reload()
    assert page.is_visible("#tour")  # looking at a step is not a skip
    page.click("#tourSkip")
    assert not page.is_visible("#tour")
    page.reload()
    assert not page.is_visible("#tour")
    page.click("#tourOpen")
    assert page.is_visible("#tour") and "1 of 8" in page.inner_text("#tourCount")
    page.keyboard.press("Escape")
    assert not page.is_visible("#tour")


def test_the_tour_goes_through_the_page_and_finishing_it_counts_as_seen(visitor):
    page, titles = visitor, []
    page.click("#tourNext")
    assert "tour-on" in page.get_attribute("#paper", "class")
    page.click("#tourBack")
    assert "Welcome" in page.inner_text("#tourTitle") and page.locator(".tour-on").count() == 0
    analyse(page)  # the page works while the tour is open
    while True:
        titles.append(page.inner_text("#tourTitle"))
        assert "appears after" not in page.inner_text("#tourText") or page.is_hidden("#history")
        if page.inner_text("#tourNext") == "Finish":
            break
        page.click("#tourNext")
    assert len(titles) == len(set(titles)) == 8 and page.locator(".tour-on").count() <= 1
    page.click("#tourNext")
    assert not page.is_visible("#tour") and page.locator(".tour-on").count() == 0
    page.reload()
    assert not page.is_visible("#tour")


def test_a_step_whose_part_is_not_on_the_page_yet_says_so(visitor):
    for _ in range(4):
        visitor.click("#tourNext")
    assert "appears after you analyse a paper" in visitor.inner_text("#tourText") and visitor.locator(".tour-on").count() == 0
