"""The shipped page shows a learner's per-concept mastery trajectory (GET /api/profiles/{name}/trajectory) in a real browser: observed answers apart from model estimates, a chart only when a trend can be read, and honest sparse and empty states."""
import json
import time
import urllib.request

import pytest

from backend.tests.test_browser_web_workflow import SAMPLE, _launch, analyse, browser  # noqa: F401  (the module's real-server launcher and Chromium fixture)

pytestmark = pytest.mark.browser


PROFILES: dict = {}  # server url -> its profile folder


def post(url, path, body, method="POST"):
    request = urllib.request.Request(url + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method=method)
    return json.load(urllib.request.urlopen(request, timeout=20))


def answer(url, question_id, concept, profile, right=True):
    from backend import learner_profile
    from backend.tutor import quiz_session

    _, _, item = quiz_session._lookup(question_id)
    path = learner_profile.profile_path(PROFILES[url], profile)
    if question_id not in (learner_profile.load_full(path)[0] or {}).get("quiz", {}):
        learner_profile.record_review(path, question_id, concept, "good")  # puts the question into the profile, as an earlier answer would (a review grade never creates one)
    post(url, "/api/review/grade", {"question_id": question_id, "concept": concept, "grade": "good", "profile": profile})
    served = json.load(urllib.request.urlopen(f"{url}/api/review/question?question_id={question_id}&profile={profile}", timeout=20))  # each serving takes one answer
    options = served["options"]
    time.sleep(3.2)  # a person reads before answering; under the provisional rapid-guess threshold the answer would not be recorded
    index = options.index(item["answer"]) if right else next(i for i, o in enumerate(options) if o != item["answer"])
    post(url, "/api/review/answer", {"question_id": question_id, "choice": index, "confidence": "medium", "profile": profile, "serving": served["serving"]})


@pytest.fixture
def lone(tmp_path):
    process, url = _launch(tmp_path / "sessions", PREREQAI_PROFILE_DIR=str(tmp_path / "profiles"))
    (tmp_path / "profiles").mkdir(exist_ok=True)
    PROFILES[url] = str(tmp_path / "profiles")
    yield url
    process.terminate()
    process.wait(timeout=10)


def open_trajectory(browser, url, profile, color_scheme="light"):  # noqa: F811
    context = browser.new_context(viewport={"width": 1100, "height": 1600}, bypass_csp=True, color_scheme=color_scheme)
    page = context.new_page()
    page.set_default_timeout(15000)
    page.goto(url)
    analyse(page, SAMPLE)  # the learner-profile panels sit with the analysis results, as the profile view does
    page.fill("#profile", profile)
    page.click("#trajectoryBtn")
    page.wait_for_function("!document.getElementById('trajectoryMsg').innerText.includes('Working')")
    return context, page


def test_several_dated_answers_show_a_chart_and_a_table_that_separate_observed_from_estimated(browser, lone, tmp_path):
    from datetime import timedelta

    from backend import learner_profile, spaced_review

    earlier = spaced_review.now() - timedelta(days=2)  # an answer two days ago: answering Softmax:1 again a moment after its answer was shown would be practice, not evidence
    learner_profile.record_quiz(tmp_path / "profiles" / "learner.json", "Softmax:1", "Softmax", "knew", moment=earlier, graded={"correct": True, "confidence": "medium", "answer_format": "choice"})
    for number in (1, 2, 3):
        answer(lone, f"Softmax:{number}", "Softmax", "learner")
    answer(lone, "Attention:1", "Attention", "learner", right=False)
    context, page = open_trajectory(browser, lone, "learner")
    try:
        softmax = page.locator("#trajectoryBody > div > div", has_text="Softmax (4 graded answers)").first
        assert softmax.locator("svg[role=img]").count() == 1 and softmax.locator("table tr").count() == 5  # header + 4 points (the legend's small samples are decorative, aria-hidden)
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
        assert page.locator("#trajectoryBody svg.trajectory [data-outcome]").count() == len(api["points"]) == 3  # one marker per point (the legend's samples carry no outcome)
        assert api["history"] == "ok" and api["quantity"] == "ability"
    finally:
        context.close()


# The chart used fixed colours (#9ec5fe, #0b5ed7, #198754, #dc3545) whatever the theme, and told a right answer from a wrong one by colour alone.
CONTRAST = """(selector) => {
  function rgb(text) { var m = text.match(/rgba?\\(([^)]+)\\)/); return m ? m[1].split(",").slice(0, 3).map(Number) : null; }
  function lum(c) { return c.map(function (v) { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }).reduce(function (s, v, i) { return s + v * [0.2126, 0.7152, 0.0722][i]; }, 0); }
  function ratio(a, b) { var x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); }
  var card = rgb(getComputedStyle(document.querySelector("#trajectoryBody").closest("section")).backgroundColor), out = {};
  document.querySelectorAll(selector).forEach(function (n) {
    var style = getComputedStyle(n), paint = n.classList.contains("wrong") || n.classList.contains("estimate") ? style.stroke : style.fill;
    out[n.getAttribute("class")] = {paint: paint, ratio: ratio(rgb(paint), card)};
  });
  return {card: card, marks: out};
}"""


def _chart(browser, lone, scheme, profile):
    for number in (1, 2, 3):
        answer(lone, f"Softmax:{number}", "Softmax", profile, right=number != 2)
    context, page = open_trajectory(browser, lone, profile, scheme)
    return context, page, page.evaluate(CONTRAST, "#trajectoryBody svg.trajectory[role=img] .right, #trajectoryBody svg.trajectory[role=img] .wrong, #trajectoryBody svg.trajectory[role=img] .estimate")


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_the_chart_takes_its_colours_from_the_theme_with_enough_contrast(browser, lone, scheme):
    context, page, found = _chart(browser, lone, scheme, f"theme-{scheme}")
    try:
        marks = found["marks"]
        assert set(marks) == {"right", "wrong", "estimate"}
        assert all(mark["ratio"] >= 3.0 for mark in marks.values()), marks  # WCAG 1.4.11: graphical objects need 3:1 against their background
        assert marks["right"]["paint"] != marks["wrong"]["paint"]
        fixed = {"rgb(158, 197, 254)", "rgb(11, 94, 215)", "rgb(25, 135, 84)", "rgb(220, 53, 69)"}
        assert not fixed & {mark["paint"] for mark in marks.values()}  # none of the old fixed colours
        variables = page.evaluate("() => ['--chart-line', '--chart-right', '--chart-wrong', '--chart-band'].map(function (v) { return getComputedStyle(document.documentElement).getPropertyValue(v).trim(); })")
        assert all(variables)
    finally:
        context.close()


def test_the_dark_and_light_themes_paint_the_chart_differently(browser, lone):
    light, _, light_found = _chart(browser, lone, "light", "both")
    light.close()
    dark, _, dark_found = _chart(browser, lone, "dark", "both")
    dark.close()
    assert light_found["card"] != dark_found["card"]
    assert all(light_found["marks"][k]["paint"] != dark_found["marks"][k]["paint"] for k in ("right", "wrong", "estimate"))


def test_right_and_wrong_answers_differ_in_shape_and_each_marker_explains_itself(browser, lone):
    context, page, _ = _chart(browser, lone, "light", "shapes")
    try:
        chart = page.locator("#trajectoryBody svg.trajectory[role=img]").first
        right, wrong = chart.locator("[data-outcome=right]"), chart.locator("[data-outcome=wrong]")
        assert right.count() == 2 and wrong.count() == 1
        assert right.evaluate_all("(ns) => ns.map(function (n) { return n.tagName; })") == ["circle", "circle"] and wrong.evaluate("(n) => n.tagName") == "path"  # not colour alone
        titles = chart.locator("title").all_text_contents()
        assert len(titles) == 3 and "wrong" in titles[1] and "right" in titles[0] and "90% interval" in titles[0]
        label = chart.get_attribute("aria-label")
        assert "2 right (discs)" in label and "1 wrong (crosses)" in label
        legend = page.locator("#trajectoryBody .legend").first.inner_text()
        assert "right answer" in legend and "wrong answer" in legend and "model estimate" in legend and "90% interval" in legend
        rows = page.locator("#trajectoryBody table").first.inner_text()
        assert rows.count("right") == 2 and rows.count("wrong") == 1  # the table still states each outcome in words
    finally:
        context.close()
