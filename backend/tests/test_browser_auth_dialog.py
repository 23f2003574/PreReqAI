"""The page asks for the access token in its own labelled dialog, and only when the server refused the CREDENTIALS. It used window.prompt for every 401 and 403, so a 403 that has nothing to do with the token
(a learner without consent for a research export) asked for a token and hid the server's message."""
import pytest

from backend.tests.test_browser_web_workflow import SAMPLE, _launch, analyse, browser  # noqa: F401  (the module's real-server launcher and Chromium fixture)
from backend.tests.test_browser_consent import call

pytestmark = pytest.mark.browser
TOKEN = "dialog-token-4711"


@pytest.fixture
def secured(tmp_path):
    (tmp_path / "profiles").mkdir()
    process, url = _launch(tmp_path / "sessions", PREREQAI_PROFILE_DIR=str(tmp_path / "profiles"), PREREQAI_API_TOKEN=TOKEN)
    call(url, "/api/profiles/ada", {"add_known": ["Calculus"]}, method="PATCH", token=TOKEN)
    yield url
    process.terminate()
    process.wait(timeout=10)


def opened(browser, url, token=None):  # noqa: F811
    context = browser.new_context(viewport={"width": 1100, "height": 1600}, bypass_csp=True)
    page = context.new_page()
    page.set_default_timeout(15000)
    page.on("dialog", lambda dialog: pytest.fail("the page used a browser prompt: " + dialog.message))
    page.goto(url)
    page.wait_for_selector("#authDialog[open]")  # the history listing on load
    if token:
        page.fill("#authToken", token)
        page.click("#authUse")
        page.wait_for_function(f"sessionStorage.getItem('prereqaiToken') === '{token}'")  # kept once the server accepted it
    return context, page


def asked(page):
    return int(page.evaluate("document.getElementById('authDialog').dataset.asked || 0"))


def test_a_missing_token_opens_a_labelled_modal_dialog_with_focus_on_the_token_field(browser, secured):
    context, page = opened(browser, secured)
    try:
        dialog = page.locator("#authDialog")
        assert dialog.evaluate("(d) => d.open && d.matches(':modal')")
        assert page.evaluate("document.activeElement.id") == "authToken"
        assert page.locator("#authToken").get_attribute("type") == "password"
        assert page.locator("label[for=authToken]").inner_text() == "Access token"
        assert page.locator("#" + dialog.get_attribute("aria-labelledby")).inner_text() == "Access token needed"
        assert "PREREQAI_API_TOKEN" in page.locator("#" + dialog.get_attribute("aria-describedby")).inner_text()
        assert page.locator("#authError").is_hidden()  # nothing was refused yet beyond the missing token
    finally:
        context.close()


def test_the_keyboard_alone_cancels_and_submits_and_focus_returns(browser, secured):
    context, page = opened(browser, secured)
    try:
        page.keyboard.press("Escape")
        page.wait_for_function("!document.getElementById('authDialog').open")
        assert page.evaluate("sessionStorage.getItem('prereqaiToken')") is None
        page.focus("#exportMine")
        page.keyboard.press("Enter")
        page.wait_for_selector("#authDialog[open]")
        assert page.evaluate("document.activeElement.id") == "authToken"
        page.keyboard.type(TOKEN)
        page.keyboard.press("Tab")
        assert page.evaluate("document.activeElement.id") == "authUse"
        with page.expect_download():
            page.keyboard.press("Enter")
        assert page.evaluate("document.activeElement.id") == "exportMine"  # back where the learner was
        assert page.evaluate("sessionStorage.getItem('prereqaiToken')") == TOKEN
    finally:
        context.close()


def test_an_invalid_token_is_said_in_the_dialog_and_a_corrected_one_is_retried(browser, secured):
    context, page = opened(browser, secured)
    try:
        page.fill("#authToken", "not-the-token")
        page.click("#authUse")
        page.wait_for_selector("#authError:not([hidden])")
        assert "not accepted" in page.locator("#authError").inner_text() and "not valid" in page.locator("#authError").inner_text()
        assert page.evaluate("sessionStorage.getItem('prereqaiToken')") is None  # a refused token is never kept
        page.fill("#authToken", TOKEN)
        page.click("#authUse")
        page.wait_for_function(f"sessionStorage.getItem('prereqaiToken') === '{TOKEN}'")  # kept once the server accepted it
        assert asked(page) == 2 and not page.locator("#authDialog").evaluate("(d) => d.open")
        analyse(page, SAMPLE)  # the corrected token now carries every request
        assert asked(page) == 2
    finally:
        context.close()


def test_a_refusal_that_is_not_about_the_token_shows_its_own_message_and_asks_nothing(browser, secured):
    context, page = opened(browser, secured, token=TOKEN)
    try:
        before = asked(page)
        result = page.evaluate("""async () => {
            var r = await fetch('/api/profiles/ada/attempt-log', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({provenance: 'real', provenance_evidence: 'study 1'})});
            return {status: r.status, body: await r.json()};
        }""")
        assert result["status"] == 403 and result["body"]["stage"] == "profiles" and "no valid consent" in result["body"]["detail"]
        assert asked(page) == before and not page.locator("#authDialog").evaluate("(d) => d.open")  # the consent refusal opened no token dialog
        assert page.evaluate("sessionStorage.getItem('prereqaiToken')") == TOKEN  # and the good token was kept
    finally:
        context.close()


def test_requests_refused_together_share_one_dialog(browser, secured):
    context, page = opened(browser, secured, token=TOKEN)
    try:
        page.evaluate("sessionStorage.removeItem('prereqaiToken')")
        before = asked(page)
        page.evaluate("() => { window.__done = Promise.all([fetch('/api/session'), fetch('/api/profiles'), fetch('/api/session')]).then(function (rs) { return rs.map(function (r) { return r.status; }); }); }")
        page.wait_for_selector("#authDialog[open]")
        page.fill("#authToken", TOKEN)
        page.click("#authUse")
        assert page.evaluate("window.__done") == [200, 200, 200] and asked(page) == before + 1
    finally:
        context.close()
