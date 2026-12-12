"""The shipped page lets a learner see, give and withdraw consent to research export of their answers (GET/PUT/DELETE /api/profiles/{name}/consent), in a real browser: nothing is given without an explicit
tick and press, the states the server reports are shown as they are, the controls work from the keyboard, and network and authentication failures say what happened."""
import json
import urllib.request

import pytest

from backend.tests.test_browser_web_workflow import SAMPLE, _launch, analyse, browser  # noqa: F401  (the module's real-server launcher and Chromium fixture)

pytestmark = pytest.mark.browser
TOKEN = "consent-test-token-0815"


def call(url, path, body=None, method="GET", token=None):
    headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})}
    request = urllib.request.Request(url + path, data=None if body is None else json.dumps(body).encode(), headers=headers, method=method)
    return json.load(urllib.request.urlopen(request, timeout=20))


def _server(tmp_path, **extra):
    (tmp_path / "profiles").mkdir(exist_ok=True)
    return _launch(tmp_path / "sessions", PREREQAI_PROFILE_DIR=str(tmp_path / "profiles"), **extra)


@pytest.fixture
def lone(tmp_path):
    process, url = _server(tmp_path)
    call(url, "/api/profiles/ada", {"add_known": ["Calculus"]}, method="PATCH")  # a profile to consent for
    yield url
    process.terminate()
    process.wait(timeout=10)


@pytest.fixture
def secured(tmp_path):
    process, url = _server(tmp_path, PREREQAI_API_TOKEN=TOKEN)
    call(url, "/api/profiles/ada", {"add_known": ["Calculus"]}, method="PATCH", token=TOKEN)
    yield url
    process.terminate()
    process.wait(timeout=10)


def open_page(browser, url, profile="ada"):  # noqa: F811
    context = browser.new_context(viewport={"width": 1100, "height": 1800}, bypass_csp=True)
    page = context.new_page()
    page.set_default_timeout(15000)
    page.goto(url)
    analyse(page, SAMPLE)  # the learner-profile panels sit with the analysis results
    page.fill("#profile", profile)
    return context, page


def state_shown(page):
    page.wait_for_selector("#consentState")
    return page.locator("#consentState").get_attribute("data-state"), page.locator("#consentState").inner_text()


def test_a_learner_reads_the_statement_gives_consent_with_an_expiry_and_withdraws_it(browser, lone):
    context, page = open_page(browser, lone)
    try:
        page.click("#consentCheck")
        state, text = state_shown(page)
        assert state == "none" and "not given consent" in text
        assert page.locator("#consentGive").is_disabled() and page.locator("#consentWithdraw").is_disabled()  # nothing can be given without the tick
        page.click("#consentDetails summary")
        statement = page.locator("#consentStatement").inner_text()
        assert "pseudonym" in statement and "withdraw" in statement and "attempt-log-export" in page.locator("#consentDetails").inner_text()
        assert call(lone, "/api/profiles/ada/consent")["state"] == "none"  # opening and reading gave nothing
        page.check("#consentAgree")
        page.fill("#consentDays", "30")
        page.click("#consentGive")
        page.wait_for_function("document.getElementById('consentState') && document.getElementById('consentState').dataset.state === 'granted'")
        text = page.locator("#consentStatus").inner_text()
        stored = call(lone, "/api/profiles/ada/consent")
        assert stored["state"] == "granted" and stored["statement"] == statement and stored["expires_at"]
        assert "Consent given on " + stored["granted_at"][:10] in text and "lapses on " + stored["expires_at"][:10] in text and "Statement on record" in text
        assert not page.locator("#consentWithdraw").is_disabled() and not page.locator("#consentAgree").is_checked()
        page.click("#consentWithdraw")
        page.wait_for_function("document.getElementById('consentState').dataset.state === 'revoked'")
        stored = call(lone, "/api/profiles/ada/consent")
        assert stored["state"] == "revoked" and "withdrew consent on " + stored["revoked_at"][:10] in page.locator("#consentStatus").inner_text()
        assert page.locator("#consentWithdraw").is_disabled()
    finally:
        context.close()


def test_consent_without_an_expiry_has_no_end_date_and_a_bad_expiry_is_refused_in_the_page(browser, lone):
    context, page = open_page(browser, lone)
    try:
        page.check("#consentAgree")
        page.fill("#consentDays", "0")
        page.click("#consentGive")
        page.wait_for_selector("#consentMsg .msg.error")
        assert "1 to 3650" in page.locator("#consentMsg").inner_text() and call(lone, "/api/profiles/ada/consent")["state"] == "none"
        page.fill("#consentDays", "")
        page.click("#consentGive")
        page.wait_for_function("document.getElementById('consentState') && document.getElementById('consentState').dataset.state === 'granted'")
        assert "no end date" in page.locator("#consentStatus").inner_text() and call(lone, "/api/profiles/ada/consent")["expires_at"] is None
    finally:
        context.close()


def test_the_consent_controls_work_from_the_keyboard_alone(browser, lone):
    context, page = open_page(browser, lone)
    try:
        page.focus("#consentCheck")
        page.keyboard.press("Enter")
        assert state_shown(page)[0] == "none"
        page.focus("#consentAgree")
        page.keyboard.press("Space")
        assert page.locator("#consentAgree").is_checked() and not page.locator("#consentGive").is_disabled()
        page.keyboard.press("Tab")
        assert page.evaluate("document.activeElement.id") == "consentDays"
        page.keyboard.type("7")
        page.keyboard.press("Tab")
        assert page.evaluate("document.activeElement.id") == "consentGive"
        page.keyboard.press("Enter")
        page.wait_for_function("document.getElementById('consentState').dataset.state === 'granted'")
        assert call(lone, "/api/profiles/ada/consent")["state"] == "granted"
        page.focus("#consentWithdraw")
        page.keyboard.press("Space")
        page.wait_for_function("document.getElementById('consentState').dataset.state === 'revoked'")
        labels = page.evaluate("() => ['consentAgree', 'consentDays'].map(function (id) { return document.querySelector('label[for=' + id + ']') ? document.querySelector('label[for=' + id + ']').innerText : ''; })")
        assert all(labels) and page.locator("#consentStatus").get_attribute("role") == "status"
    finally:
        context.close()


def test_a_network_failure_says_nothing_was_changed(browser, lone):
    context, page = open_page(browser, lone)
    try:
        page.route("**/api/profiles/ada/consent", lambda route: route.abort())
        page.check("#consentAgree")
        page.click("#consentGive")
        page.wait_for_selector("#consentMsg .msg.error")
        assert "Could not reach" in page.locator("#consentMsg").inner_text() and "not changed" in page.locator("#consentMsg").inner_text()
        assert call(lone, "/api/profiles/ada/consent")["state"] == "none"
    finally:
        context.close()


def test_a_missing_profile_and_a_server_refusal_show_the_servers_own_message(browser, lone):
    context, page = open_page(browser, lone, profile="nobody")
    try:
        page.check("#consentAgree")
        page.click("#consentGive")
        page.wait_for_selector("#consentMsg .msg.error")
        assert "no profile named 'nobody'" in page.locator("#consentMsg").inner_text()
    finally:
        context.close()


def test_a_refused_token_asks_again_in_the_page_and_a_cancel_shows_the_refusal(browser, secured):
    context = browser.new_context(viewport={"width": 1100, "height": 1800}, bypass_csp=True)
    page = context.new_page()
    page.set_default_timeout(15000)
    try:
        page.goto(secured)
        page.wait_for_selector("#authDialog[open]")  # the history listing on load asks first
        page.fill("#authToken", TOKEN)
        page.click("#authUse")
        page.wait_for_function(f"sessionStorage.getItem('prereqaiToken') === '{TOKEN}'")
        analyse(page, SAMPLE)
        page.fill("#profile", "ada")
        page.evaluate("sessionStorage.setItem('prereqaiToken', 'wrong-token')")  # the kept token has since been rotated
        page.click("#consentCheck")
        page.wait_for_selector("#authDialog[open]")
        assert "not accepted" in page.locator("#authError").inner_text()
        page.click("#authCancel")
        page.wait_for_selector("#consentMsg .msg.error")
        assert "access token is not valid" in page.locator("#consentMsg").inner_text()
        assert call(secured, "/api/profiles/ada/consent", token=TOKEN)["state"] == "none"
        page.click("#consentCheck")  # a corrected token works without reloading
        page.wait_for_selector("#authDialog[open]")
        page.fill("#authToken", TOKEN)
        page.click("#authUse")
        assert state_shown(page)[0] == "none"
    finally:
        context.close()
