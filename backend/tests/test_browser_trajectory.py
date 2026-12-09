"""The shipped page shows a learner's per-concept mastery trajectory (GET /api/profiles/{name}/trajectory) in a real browser: observed answers apart from model estimates, a chart only when a trend can be read, and honest sparse and empty states."""
import json
import urllib.request

import pytest

from backend.tests.test_browser_web_workflow import SAMPLE, _launch, analyse, browser  # noqa: F401  (the module's real-server launcher and Chromium fixture)

pytestmark = pytest.mark.browser


def post(url, path, body, method="POST"):
    request = urllib.request.Request(url + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method=method)
    return json.load(urllib.request.urlopen(request, timeout=20))


def answer(url, question_id, concept, profile, right=True):
    from backend.tutor import diagnostic, quiz_session

    _, _, item = quiz_session._lookup(question_id)
    post(url, "/api/review/grade", {"question_id": question_id, "concept": concept, "grade": "good", "profile": profile})
    entry = json.load(urllib.request.urlopen(f"{url}/api/profiles/{profile}/export", timeout=20))["quiz"][question_id]
    options = diagnostic.order_for_attempt(question_id, entry.get("graded_attempts", 0) + entry.get("attempts", 0))
    index = options.index(item["answer"]) if right else next(i for i, o in enumerate(options) if o != item["answer"])
    post(url, "/api/review/answer", {"question_id": question_id, "choice": index, "confidence": "medium", "profile": profile})


@pytest.fixture
def lone(tmp_path):
    process, url = _launch(tmp_path / "sessions", PREREQAI_PROFILE_DIR=str(tmp_path / "profiles"))
    (tmp_path / "profiles").mkdir(exist_ok=True)
    yield url
    process.terminate()
    process.wait(timeout=10)


def open_trajectory(browser, url, profile):  # noqa: F811
    context = browser.new_context(viewport={"width": 1100, "height": 1600}, bypass_csp=True)
    page = context.new_page()
    page.set_default_timeout(15000)
    page.goto(url)
    analyse(page, SAMPLE)  # the learner-profile panels sit with the analysis results, as the profile view does
    page.fill("#profile", profile)
    page.click("#trajectoryBtn")
    page.wait_for_function("!document.getElementById('trajectoryMsg').innerText.includes('Working')")
    return context, page


def test_several_dated_answers_show_a_chart_and_a_table_that_separate_observed_from_estimated(browser, lone):
    for number in (1, 2, 3, 1):
        answer(lone, f"Softmax:{number}", "Softmax", "learner")
    answer(lone, "Attention:1", "Attention", "learner", right=False)
    context, page = open_trajectory(browser, lone, "learner")
    try:
        softmax = page.locator("#trajectoryBody > div > div", has_text="Softmax (4 graded answers)").first
        assert softmax.locator("svg").count() == 1 and softmax.locator("table tr").count() == 5  # header + 4 points
        header = softmax.locator("th").all_inner_texts()
        assert "Observed answer" in header and "Model estimate" in header and "90% interval" in header
        assert "right" in softmax.locator("table").inner_text()
        attention = page.locator("#trajectoryBody > div > div", has_text="Attention (1 graded answer)").first
        assert attention.locator("svg").count() == 0  # one observation is not a trend: no chart
        assert "too few to read a trend" in attention.inner_text() and "wrong" in attention.inner_text()
    finally:
        context.close()


def test_a_profile_without_graded_answers_says_there_is_no_progress_and_a_missing_profile_says_so(browser, lone):
    post(lone, "/api/profiles/empty", {"add_known": ["Calculus"]}, method="PATCH")
    context, page = open_trajectory(browser, lone, "empty")
    try:
        assert "no progress to show" in page.locator("#trajectoryBody").inner_text() and page.locator("#trajectoryBody svg").count() == 0
        page.fill("#profile", "nobody")
        page.click("#trajectoryBtn")
        page.wait_for_function("document.getElementById('trajectoryMsg').innerText.includes('nobody')")
    finally:
        context.close()


def test_the_page_never_invents_points_it_draws_exactly_the_points_the_api_returns(browser, lone):
    for number in (1, 2, 3):
        answer(lone, f"Softmax:{number}", "Softmax", "exact")
    api = json.load(urllib.request.urlopen(lone + "/api/profiles/exact/trajectory", timeout=20))["concepts"][0]
    context, page = open_trajectory(browser, lone, "exact")
    try:
        assert page.locator("#trajectoryBody svg circle").count() == len(api["points"]) == 3
        assert api["history"] == "ok" and api["quantity"] == "ability"
    finally:
        context.close()
