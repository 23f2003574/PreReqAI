"""The adapted plan on the page lets the learner allow, and withdraw, adapting a plan whose extraction is in doubt.

Before this, the page only warned that the plan would not follow the answers "until you confirm it", and nothing on the page could confirm: POST /api/session/{id}/adaptive-plan/confirm had no
control. The plan view now shows the state and a button that calls the endpoint both ways. The sample paper reads cleanly, so the test marks the adapted plan guarded on its way to the page (a
Playwright route) and leaves everything else, including the confirmation itself, to the real server."""
import json

import pytest

from backend.tests.test_browser_web_workflow import analyse, browser, page, server  # noqa: F401  (the module's real-server launcher, Chromium and page fixtures)

pytestmark = pytest.mark.browser


def _guarded_plan(route):
    response = route.fetch()
    body = response.json()
    body["guard_adaptation"] = True
    body["guarded"] = not body["adaptation_confirmed"]
    route.fulfill(response=response, body=json.dumps(body))


def _confirmed(page):  # noqa: F811
    return page.evaluate("async () => { const sid = (await (await fetch('/api/session')).json()).sessions[0].session_id; return (await (await fetch('/api/session/' + sid + '/adaptive-plan')).json()).adaptation_confirmed; }")


def test_the_learner_can_allow_and_withdraw_adapting_a_guarded_plan(page):  # noqa: F811
    analyse(page)
    page.route("**/adaptive-plan", _guarded_plan)
    page.click("#adStart")
    page.wait_for_selector("#adConfirm")
    assert page.locator("#adConfirm").inner_text() == "Adapt my plan anyway" and "until you allow it" in page.locator("#adPlan").inner_text()
    assert _confirmed(page) is False
    page.click("#adConfirm")
    page.wait_for_selector("#adConfirm:has-text('Stop adapting my plan')")
    assert _confirmed(page) is True and "You allowed this plan" in page.locator("#adPlan").inner_text()
    page.click("#adConfirm")
    page.wait_for_selector("#adConfirm:has-text('Adapt my plan anyway')")
    assert _confirmed(page) is False


def test_a_plan_that_reads_cleanly_shows_no_confirmation_control(page):  # noqa: F811
    analyse(page)
    page.click("#adStart")
    page.wait_for_selector("#adPlan h3")
    assert page.locator("#adConfirm").count() == 0
