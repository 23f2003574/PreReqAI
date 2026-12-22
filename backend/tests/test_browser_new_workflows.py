"""Real-browser tests of the evidence, quiz explanation, review queue, calendar, reading list, curriculum, profile and cited-answer workflows: the page is driven by clicks and typing
against a real server (a stand-in for Google's package answers the Gemini tutor; nothing else is faked, and nothing leaves the machine except that no request to arXiv is allowed to run)."""
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from backend.tests.test_browser_web_workflow import ROOT, SAMPLE, _launch, analyse, browser  # noqa: E402,F401  (the shared server launcher and Chromium fixture)

pytestmark = pytest.mark.browser
DPO = ROOT / "backend" / "prereqai_eval" / "benchmark" / "pdfs" / "dpo.pdf"
MIXTRAL = ROOT / "backend" / "prereqai_eval" / "benchmark" / "pdfs" / "mixtral.pdf"
STUB = Path(__file__).resolve().parent / "browser_support"


@pytest.fixture
def rich(tmp_path):
    """A server with a profile directory and the stand-in Gemini package enabled (a key is required to enable it, a dummy one)."""
    process, url = _launch(tmp_path / "sessions", PREREQAI_PROFILE_DIR=str(tmp_path / "profiles"), PREREQAI_TUTOR_PROVIDER="gemini", GEMINI_API_KEY="stand-in",
                           PYTHONPATH=f"{STUB}{os.pathsep}{ROOT}")
    yield url, tmp_path
    process.terminate()
    process.wait(timeout=10)


@pytest.fixture
def plain(tmp_path):
    process, url = _launch(tmp_path / "sessions")
    yield url
    process.terminate()
    process.wait(timeout=10)


def open_page(browser, url, timeout=60000):
    context = browser.new_context(viewport={"width": 1100, "height": 1800}, bypass_csp=True)  # Playwright waits evaluate strings; the page is served with a strict CSP
    page = context.new_page()
    page.set_default_timeout(timeout)
    page.goto(url)
    return context, page


def test_evidence_is_shown_with_page_section_and_passage_id_and_can_be_opened(browser, plain):
    context, page = open_page(browser, plain)
    analyse(page)
    summary = page.locator("#concepts details summary").first
    assert "passage" in summary.inner_text()
    summary.click()
    quote = page.locator("#concepts details[open] blockquote").first
    assert quote.is_visible() and len(quote.inner_text()) > 20 and quote.inner_text().startswith("“")
    assert re.search(r"Page \d+, section .+ \[p-[0-9a-f]{10}\]", page.locator("#concepts details[open] p.meta").first.inner_text())
    context.close()


def test_the_quiz_explanation_appears_only_after_the_answer_is_revealed(browser, plain):
    context, page = open_page(browser, plain)
    analyse(page, DPO)
    page.select_option("#quizConcept", "Reward Model")
    page.click("#quizNext")
    page.wait_for_selector("#quizCard button:has-text('Show answer')")
    assert page.locator("#quizExplanation").count() == 0
    page.click("#quizCard button:has-text('Show answer')")
    page.wait_for_selector("#quizExplanation")
    assert page.locator("#quizExplanation").inner_text().startswith("Why: ") and "Answer: " in page.locator("#quizCard").inner_text()
    context.close()


def test_the_review_queue_lists_due_questions_and_practising_one_opens_its_question(browser, rich):
    from backend import learner_profile, spaced_review

    url, tmp = rich
    context, page = open_page(browser, url)
    analyse(page)
    learner_profile.record_quiz(tmp / "profiles" / "default.json", "Softmax:1", "Softmax", "missed", spaced_review.now() - timedelta(days=2))
    page.click("#reviewBtn")
    page.wait_for_selector("#reviewList button:has-text('Practise Softmax')")
    assert "Softmax:1" in page.locator("#reviewList").inner_text() and "overdue" in page.locator("#reviewList").inner_text()
    page.click("#reviewList button:has-text('Practise Softmax')")
    page.wait_for_selector("#quizCard .card")
    assert page.locator("#quizCard").inner_text().startswith("Softmax")
    context.close()


def test_the_review_queue_says_so_when_nothing_is_due_or_profiles_are_off(browser, rich, plain):
    context, page = open_page(browser, rich[0])
    analyse(page)
    page.click("#reviewBtn")
    page.wait_for_selector("#reviewList p")
    assert "Nothing is due" in page.locator("#reviewList").inner_text()
    context.close()
    context, page = open_page(browser, plain)
    analyse(page)
    page.click("#reviewBtn")
    page.wait_for_selector("#reviewMsg .error, #reviewMsg [class*=error]")
    assert "profile" in page.locator("#reviewMsg").inner_text().lower()
    context.close()


def test_the_calendar_shows_feasibility_dates_a_download_link_and_missed_work(browser, plain):
    context, page = open_page(browser, plain)
    analyse(page)
    page.click("#calendarBtn")
    page.wait_for_selector("#calendarBox table")
    assert page.locator("#calendarBox table tr").count() >= 2 and "No deadline" in page.locator("#calendarMsg").inner_text()
    page.fill("#deadline", (datetime.now(timezone.utc) + timedelta(days=2)).strftime("%Y-%m-%d"))
    page.click("#calendarBtn")
    page.wait_for_function("document.querySelector('#calendarMsg').innerText.includes('study days')")
    assert "more a day" in page.locator("#calendarMsg").inner_text()  # a deadline too close to finish: the extra daily hours are named
    assert page.locator("#icsLink").is_visible() and "calendar.ics" in page.get_attribute("#icsLink", "href")
    sid = page.evaluate("localStorage.getItem(Object.keys(localStorage)[0])")
    long_ago = (datetime.now(timezone.utc) - timedelta(days=10)).strftime("%Y-%m-%d")
    assert page.evaluate("async ([sid, d]) => (await fetch('/api/session/' + sid + '/plan-start?date=' + d, {method: 'POST'})).status", [sid, long_ago]) == 200
    page.reload()
    page.wait_for_selector("#results:not([hidden])")
    page.click("#calendarBtn")
    page.wait_for_selector("#missedBox p.warn")
    assert "nothing is lost" in page.locator("#missedBox").inner_text() and "planned for" in page.locator("#missedBox").inner_text()
    page.click("#restartPlan")
    page.wait_for_function("document.querySelector('#missedBox').innerText.trim() === ''")
    context.close()


def test_the_reading_list_is_fetched_on_a_click_and_a_work_is_analysed_only_when_chosen(browser, plain):
    context, page = open_page(browser, plain)
    analyse(page, MIXTRAL)
    analysis_requests = []  # from here on, a request to analyse a paper is caught: the test never downloads one
    page.route("**/api/prerequisites/analyze", lambda route: (analysis_requests.append(route.request.post_data or ""), route.fulfill(status=422, content_type="application/json",
               body=json.dumps({"status": "failure", "stage": "x", "detail": "blocked by the test", "hint": "no download in tests"}))))

    page.click("#readingBtn")
    page.wait_for_selector("#readingList .card")
    assert page.locator("#readingList .card").count() >= 5 and analysis_requests == []  # listing downloads and analyses nothing
    page.locator("#readingList .card button:has-text('Analyse this next')").first.click()
    page.wait_for_timeout(500)
    assert len(analysis_requests) == 1 and re.search(r'name="source"\r\n\r\n(arXiv:|10\.)', analysis_requests[0])  # one explicit request, carrying the chosen work
    context.close()


def test_a_curriculum_is_planned_from_ticked_analyses_and_one_tick_is_an_error(browser, plain):
    context, page = open_page(browser, plain)
    analyse(page)
    analyse(page, DPO)
    page.reload()
    page.wait_for_selector("#historyList .card")
    page.click("#curriculumBtn")
    assert "at least two" in page.locator("#curriculumMsg").inner_text()
    page.locator("#historyList input.pick").nth(0).check()
    page.click("#curriculumBtn")
    assert "at least two" in page.locator("#curriculumMsg").inner_text()
    page.locator("#historyList input.pick").nth(1).check()
    page.click("#curriculumBtn")
    page.wait_for_selector("#curriculumBox .card")
    text = page.locator("#curriculumBox").inner_text()
    assert text.startswith("Together:") and "1. " in text and "2. " in text and page.locator("#curriculumBox table").count() == 1
    context.close()


def test_the_profile_can_be_shown_edited_forgotten_and_exported(browser, rich):
    url, tmp = rich
    context, page = open_page(browser, url)
    page.fill("#profile", "me")
    analyse(page)
    page.fill("#profile", "ghost")
    page.click("#profileBtn")
    page.wait_for_selector("#profileMsg .error, #profileMsg [class*=error]")  # no profile of that name exists
    page.fill("#profile", "me")
    page.click("#profileBtn")
    page.wait_for_selector("#profileBody h3")
    page.fill("#profileConcept", "linear algebra")
    page.click("#profileKnown")
    page.wait_for_selector("#profileBody button[aria-label='Forget Linear Algebra']")
    assert "Known (1)" in page.locator("#profileBody").inner_text() and json.loads((tmp / "profiles" / "me.json").read_text())["known"] == ["Linear Algebra"]
    assert page.locator("#profileExport").is_visible() and page.get_attribute("#profileExport", "href").endswith("/api/profiles/me/export")
    page.click("#profileBody button[aria-label='Forget Linear Algebra']")
    page.wait_for_function("document.querySelector('#profileBody').innerText.includes('Known (0)')")
    assert json.loads((tmp / "profiles" / "me.json").read_text())["known"] == []
    page.fill("#profileConcept", "Astrology")
    page.click("#profileKnown")
    page.wait_for_selector("#profileMsg .error, #profileMsg [class*=error]")
    assert "Astrology" in page.locator("#profileMsg").inner_text()  # an invalid name is refused with its reason
    context.close()


def test_a_cited_tutor_answer_shows_its_verified_quotation(browser, rich):
    url, _ = rich
    context, page = open_page(browser, url)
    analyse(page)
    page.fill("#question", "What is attention?")
    page.click("#askBtn")
    page.wait_for_selector("#answers .card blockquote")
    card = page.locator("#answers .card").first
    assert "Checked against the paper" in card.inner_text() and "(page" in card.locator("blockquote").first.inner_text() and "generated by" in card.inner_text()
    context.close()


def test_the_prerequisite_tree_opens_and_closes_and_names_every_level(browser, plain):
    context, page = open_page(browser, plain)
    analyse(page)
    assert page.locator("#tree details.node").count() >= 1
    page.click("#treeOpen")
    assert page.locator("#tree details.node:not([open])").count() == 0
    assert "Transformer" in page.locator("#tree").inner_text() and "Linear Algebra" in page.locator("#tree").inner_text()  # a prerequisite of a prerequisite
    page.click("#treeClose")
    assert page.locator("#tree details.node[open]").count() == 0
    first = page.locator("#tree details.node > summary").first
    first.click()  # one branch opens on its own, by keyboard-reachable summary
    assert page.locator("#tree details.node[open]").count() >= 1
    context.close()


def test_mathematics_difficulty_roadmap_and_actions_panels_show_the_report(browser, plain):
    context, page = open_page(browser, plain)
    analyse(page)
    math = page.locator("#math").inner_text()
    assert "Extraction confidence:" in page.locator("#confidence").inner_text()  # the learner is told how far to trust the extraction
    assert "Linear Algebra" in math and "Calculus" in math and "No display equations were found" in math and "No specific mathematical notation PreReqAI knows was recognised" in math  # the sample paper has no equations: said, not blank
    assert page.locator("#why").inner_text().startswith("Advanced") and "Missing Prerequisites" in page.locator("#why").inner_text()
    roadmap = page.locator("#roadmap").inner_text()
    assert "Roadmap (in study order)" in roadmap and "MIT 18.06 Linear Algebra" in roadmap and "Next actions" in roadmap and "Study Linear Algebra" in roadmap
    context.close()


def test_a_real_papers_equations_and_empty_states_are_readable(browser, plain):
    context, page = open_page(browser, plain)
    analyse(page, DPO)
    math = page.locator("#math").inner_text()
    assert re.search(r"Equation \(7\), page 4, section 4 Direct Preference Optimization", math) and "LDPO" in math
    assert "Specific skills your equations need" in math and "Expectation of a random variable" in math and "Eq. (7), p. 4" in math  # the skills, each with its equation
    context.close()


def test_a_garbled_equation_is_shown_with_a_visible_accessible_warning_and_a_clean_one_is_not(browser, plain):
    context, page = open_page(browser, plain)
    analyse(page, DPO)
    notes = page.locator("#math [data-equation-quality=garbled]")
    assert notes.count() >= 5 and all(notes.nth(i).is_visible() and notes.nth(i).get_attribute("role") == "note" for i in range(notes.count()))
    assert "Reading unreliable" in notes.first.inner_text() and "not used for quiz questions" in notes.first.inner_text()
    cards = page.locator("#math .card")
    assert cards.filter(has_text="Equation (1),").locator("[data-equation-quality]").count() == 0  # a clean equation carries no warning
    context.close()


def test_the_new_panels_survive_a_study_action_and_never_run_injected_markup(browser, plain):
    context, page = open_page(browser, plain)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    analyse(page)
    page.locator("#plan input[type=checkbox]").first.check()
    page.wait_for_function("document.querySelectorAll('#tree .badge.studied').length >= 1")
    assert not errors and page.locator("#tree script, #math script, #roadmap script").count() == 0
    context.close()


def test_paper_questions_are_answered_checked_against_the_paper_and_recorded(browser, plain):
    context, page = open_page(browser, plain)
    analyse(page, DPO)
    page.click("#pqNext")
    page.wait_for_selector("#pqPrompt")
    prompt = page.locator("#pqPrompt").inner_text()
    assert "_____" in prompt and page.locator("#pqAnswer").count() == 0  # the answer is not on the page before it is asked for
    assert re.fullmatch(r"Question \d+ of \d+", page.locator("#pqMeta").inner_text().strip())  # nor is the concept, which is usually the answer itself
    page.fill("#pqAttempt", "zebra")
    page.click("#pqCard button:has-text('Check and show the answer')")
    page.wait_for_selector("#pqAnswer")
    assert page.locator("#pqCard blockquote").inner_text().startswith("“") and re.search(r"Page \d+, section ", page.locator("#pqCard").inner_text())
    assert "Your answer was: zebra" in page.locator("#pqCard").inner_text()
    assert "Assessed: not correct" in page.locator("#pqCard").inner_text()  # the server graded the wrong answer before showing the quotation
    assert re.fullmatch(r"Question \d+ of \d+ \(.+\)", page.locator("#pqMeta").inner_text().strip())  # the verdict names the concept
    page.wait_for_function("document.querySelector('#pqMsg').innerText.indexOf('Assessed') >= 0")
    table = page.locator("#mastery").inner_text()
    assert "0 of 1" in table and "needs practice" in table and re.search(r"\d+% \(\d+\u2013\d+%\)", table) and "mastered" not in table  # the model's estimate and range, from the assessed answer
    page.click("#pqNext")
    page.wait_for_function("(old) => { var e = document.querySelector('#pqPrompt'); return e && e.innerText !== old; }", arg=prompt)  # the answered card stays on screen until the next one arrives
    assert page.locator("#pqPrompt").inner_text() != prompt  # the next question is a different one
    context.close()


def test_the_profile_table_shows_the_estimate_its_range_the_refresh_state_and_survives_old_entries(browser, rich):
    from backend import learner_profile, spaced_review
    url, tmp = rich
    now = spaced_review.now()

    def entry(concept, days_ago, graded=True):
        seen = spaced_review.stamp(now - timedelta(days=days_ago))
        return {"concept": concept, "attempts": 2, "knew": 2, "missed": 0, "streak": 2, "last_outcome": "knew", "first_seen": "2026-10-01T00:00:00Z", "last_seen": seen, "interval_hours": 72.0, "due": seen,
                **({"graded_attempts": 4, "graded_correct": 4, "graded_streak": 4} if graded else {})}
    quiz = {"Calculus:1": entry("Calculus", 1), "Calculus:2": entry("Calculus", 1), "Probability:1": entry("Probability", 40), "Probability:2": entry("Probability", 40), "Softmax:1": entry("Softmax", 3, graded=False)}
    learner_profile.save(tmp / "profiles" / "me.json", [], [], quiz)
    context, page = open_page(browser, url)
    page.fill("#profile", "me")
    analyse(page)
    page.fill("#profile", "me")
    page.click("#profileBtn")
    page.wait_for_selector("#profileBody table")
    rows = {row.locator("td").first.inner_text(): row.inner_text() for row in page.locator("#profileBody table tr").all() if row.locator("td").count()}
    assert "mastered" in rows["Calculus"] and re.search(r"ability \d+% \(90% interval \d+-\d+%\)", rows["Calculus"]) and "1 day(s) ago" in rows["Calculus"]
    assert "Needs refresh" in rows["Probability"] and "40 days ago" in rows["Probability"] and "answer a few questions again" in rows["Probability"] and "at your last graded answer" in rows["Probability"]
    assert "no graded answers yet" in rows["Softmax"] and "range" not in rows["Softmax"]
    assert "not a calibrated probability" in page.locator("#profileBody").inner_text()
    context.close()


def enter_token(page, token, expect_error=None):
    """Answer the page's own access-token dialog (it replaced window.prompt): wait for it, check its message, type the token and submit."""
    page.wait_for_selector("#authDialog[open]")
    if expect_error is not None:
        assert expect_error in page.locator("#authError").inner_text()
    page.fill("#authToken", token)
    page.click("#authUse")


def asked(page):
    return int(page.evaluate("document.getElementById('authDialog').dataset.asked || 0"))


def test_the_page_asks_for_the_access_token_once_and_then_works_with_it(browser, tmp_path):
    process, url = _launch(tmp_path / "sessions", PREREQAI_API_TOKEN="browser-token-1")
    try:
        context, page = open_page(browser, url)
        page.on("dialog", lambda dialog: pytest.fail("the page used a browser prompt: " + dialog.message))
        enter_token(page, "browser-token-1")  # the history listing on load is the first /api/ call
        page.wait_for_function("sessionStorage.getItem('prereqaiToken') === 'browser-token-1'")
        assert "PREREQAI_API_TOKEN" in page.locator("#authWhy").inner_text()
        analyse(page)  # every later /api/ call carries the token: nothing is asked again
        assert asked(page) == 1
        assert page.evaluate("sessionStorage.getItem('prereqaiToken')") == "browser-token-1"
        assert page.locator("#concepts").inner_text().strip()
        context.close()
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_a_due_review_is_answered_in_the_page_and_graded_by_the_server(browser, rich):
    from backend import learner_profile, spaced_review
    from backend.tutor.quiz_session import ASKABLE

    url, tmp = rich
    context, page = open_page(browser, url)
    analyse(page)
    learner_profile.record_quiz(tmp / "profiles" / "default.json", "Softmax:1", "Softmax", "missed", spaced_review.now() - timedelta(days=2))
    page.click("#reviewBtn")
    page.wait_for_selector("#reviewList button:has-text('Answer it')")
    page.click("#reviewList button:has-text('Answer it')")
    page.wait_for_selector("#reviewList input[type=radio]")
    page.locator("#reviewList label", has_text=ASKABLE["Softmax"][0]["answer"][:40]).locator("input").check()
    page.select_option("#reviewList select", "high")
    page.wait_for_timeout(3200)  # a person reads first; a faster answer is a provisional rapid guess and is not recorded
    page.click("#reviewList button:has-text('Check my answer')")
    page.wait_for_selector("#reviewList [role=status]:has-text('Correct')")
    assert page.locator("#reviewList button:has-text('Check my answer')").is_disabled()  # one answer per serving
    entry = learner_profile.load_full(tmp / "profiles" / "default.json")[0]["quiz"]["Softmax:1"]
    assert entry["graded_attempts"] == 1 and entry["graded_history"][-1].startswith("1h@") and entry["last_grade"] == "easy"
    again = page.evaluate("""async () => {
      const served = await (await fetch('/api/review/question?question_id=Softmax:1')).json();
      const body = {question_id: 'Softmax:1', choice: 0, confidence: 'high', serving: served.serving};
      const post = () => fetch('/api/review/answer', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
      const first = await (await post()).json(), second = await post();
      return {graded: served.graded, evidence: first.evidence, recorded: first.recorded, second: second.status};
    }""")
    assert again == {"graded": False, "evidence": "practice", "recorded": False, "second": 409}  # seen the answer a moment ago: practice; the same serving cannot be answered twice
    assert learner_profile.load_full(tmp / "profiles" / "default.json")[0]["quiz"]["Softmax:1"]["graded_attempts"] == 1
    context.close()


def test_the_page_analyses_through_an_asynchronous_job_and_shows_the_result(browser, plain):
    context, page = open_page(browser, plain)
    seen = []
    page.on("request", lambda request: seen.append((request.method, request.url, request.headers.get("prefer"))))
    analyse(page)
    assert any(method == "POST" and url.endswith("/api/prerequisites/analyze") and prefer == "respond-async" for method, url, prefer in seen)
    assert any(method == "GET" and "/api/prerequisites/jobs/" in url for method, url, prefer in seen)  # it polled the job
    assert page.locator("#results").is_visible() and page.locator("#cancelJob").count() == 0  # the cancel button is gone once the job ended
    context.close()


def test_a_paper_with_nothing_to_analyse_shows_readiness_as_not_assessed_not_ready(browser, plain, tmp_path):
    import pymupdf

    paper = tmp_path / "plain.pdf"  # readable English that names no concept of the registry
    document = pymupdf.open()
    document.new_page().insert_text((72, 72), "The market opened early today. Shoppers bought fresh bread and vegetables from the stalls near the river.")
    paper.write_bytes(document.tobytes())
    context, page = open_page(browser, plain)
    analyse(page, paper)
    text = page.locator("#results").inner_text()
    assert "Not assessed" in text and "Ready to Read" not in text and "100%" not in text and "null" not in text
    context.close()


def test_a_pdf_with_no_readable_text_shows_the_failure_and_its_hint_not_a_plan(browser, plain, tmp_path):
    import pymupdf

    blank = tmp_path / "blank.pdf"
    document = pymupdf.open()
    document.new_page()
    blank.write_bytes(document.tobytes())
    context, page = open_page(browser, plain)
    page.set_input_files("#paper", str(blank))
    page.click("#submit")
    page.wait_for_function("document.body.innerText.includes('No readable text')")
    body = page.locator("body").inner_text()
    assert "No readable text" in body and "OCR" in body and "Ready to Read" not in body and page.locator("#results").is_hidden()
    context.close()


def seed_graph_profile(path):
    """A learner who mastered Chain-of-Thought over six spaced graded answers and answered Attention wrongly, so the graph infers its prerequisites and caps it."""
    from backend import learner_profile, spaced_review

    now = spaced_review.now()
    for n in range(6):
        learner_profile.record_quiz(path, f"Chain-of-Thought:{n % 3 + 1}", "Chain-of-Thought", "knew", now - timedelta(days=7 - n), graded={"correct": True, "confidence": "high"})
    for n in range(4):
        learner_profile.record_quiz(path, f"Attention:{n % 3 + 1}", "Attention", "missed", now - timedelta(days=3, hours=-n * 13), graded={"correct": False, "confidence": "medium"})


def test_the_profile_shows_inferred_and_capped_mastery_with_its_provenance_and_never_as_mastered(browser, rich):
    url, tmp = rich
    (tmp / "profiles").mkdir(exist_ok=True)
    seed_graph_profile(tmp / "profiles" / "me.json")
    context, page = open_page(browser, url)
    analyse(page)
    page.fill("#profile", "me")
    page.click("#profileBtn")
    page.wait_for_selector("#profileBody h3:has-text('Evidence from the prerequisite graph')")
    rows = {}
    for r in page.locator("#profileBody table").nth(1).locator("tr").all():
        cells = [c.inner_text().strip() for c in r.locator("td").all()]
        if cells:
            rows[cells[0]] = cells
    llm = rows["Large Language Model"]
    assert "inferred" in llm[1].lower() and "(inferred)" in llm[2] and llm[3] == "no graded answers" and "mastered Chain-of-Thought" in llm[4]
    capped = rows["Chain-of-Thought"]
    assert "weak prerequisite" in capped[1] and capped[2] == "70%" and capped[3] == "95%" and "Attention" in capped[4]  # shown capped; the direct 95% is kept beside it
    assert all("mastered" not in row[1].lower() or "inferred" in row[1].lower() for row in rows.values())
    graph_text = page.locator("#profileBody table").nth(1).inner_text()
    assert "Mastered" not in graph_text and "inferred, not assessed" in page.locator("#profileBody").inner_text().replace("Inferred, not", "inferred, not")
    context.close()


def test_the_graph_evidence_section_is_absent_when_the_graph_changes_nothing(browser, rich):
    from backend import learner_profile

    url, tmp = rich
    (tmp / "profiles").mkdir(exist_ok=True)
    (tmp / "profiles" / "plain.json").write_text(json.dumps({"format": "prereqai-learner-profile", "schema_version": 3, "known": ["Calculus"], "studied": [], "quiz": {}}))
    context, page = open_page(browser, url)
    analyse(page)
    page.fill("#profile", "plain")
    page.click("#profileBtn")
    page.wait_for_selector("#profileBody h3")
    assert "Evidence from the prerequisite graph" not in page.locator("#profileBody").inner_text()
    context.close()


def test_my_data_downloads_the_export_and_erase_needs_the_typed_word_and_can_be_cancelled(browser, plain):
    context, page = open_page(browser, plain)
    analyse(page)
    page.wait_for_selector("#historyList .card")
    with page.expect_download() as download:
        page.click("#exportMine")
    exported = json.loads(Path(download.value.path()).read_text(encoding="utf-8"))
    assert download.value.suggested_filename == "prereqai-my-data.json" and exported["status"] == "success" and exported["sessions"]
    page.click("#eraseStart")
    assert page.locator("#eraseGo").is_disabled()
    page.fill("#eraseConfirm", "erase")
    assert page.locator("#eraseGo").is_disabled()
    page.click("#eraseCancel")
    assert page.locator("#eraseBox").is_hidden() and "Nothing was erased" in page.locator("#mydataMsg").inner_text() and page.locator("#historyList .card").count() == 1
    page.click("#eraseStart")
    page.fill("#eraseConfirm", "ERASE")
    page.click("#eraseGo")
    page.wait_for_function("document.querySelector('#historyList .card') === null")
    assert "erased" in page.locator("#mydataMsg").inner_text() and page.locator("#results").is_hidden()
    context.close()


def test_my_data_says_so_when_the_token_is_not_accepted_and_works_with_a_good_one(browser, tmp_path):
    process, url = _launch(tmp_path / "sessions", PREREQAI_API_TOKEN="mine-token-1")
    try:
        context, page = open_page(browser, url)
        page.wait_for_selector("#authDialog[open]")
        page.click("#authCancel")  # the history listing on load: the learner does not enter a token yet
        page.click("#exportMine")
        enter_token(page, "wrong-token")
        page.wait_for_selector("#authError:not([hidden])")  # a wrong token is said in the dialog, which asks again
        assert "not accepted" in page.locator("#authError").inner_text()
        page.click("#authCancel")
        page.wait_for_function("document.querySelector('#mydataMsg').innerText.includes('not accepted')")
        assert page.evaluate("sessionStorage.getItem('prereqaiToken')") is None
        with page.expect_download():
            page.click("#exportMine")
            enter_token(page, "mine-token-1")
        assert page.evaluate("sessionStorage.getItem('prereqaiToken')") == "mine-token-1"
        page.click("#eraseStart")
        page.fill("#eraseConfirm", "ERASE")
        page.click("#eraseGo")
        page.wait_for_function("document.querySelector('#mydataMsg').innerText.includes('was erased')")
        context.close()
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_the_prerequisite_table_shows_the_evidence_grade_and_the_quoted_sentence(browser, plain):
    context, page = open_page(browser, plain)
    analyse(page, DPO)
    table = page.locator("#gaps table")
    assert "Quoted evidence" in table.locator("th").all_inner_texts()
    text = table.inner_text()
    assert "Stated in the paper" in text and "Not discussed in the paper" in text
    assert page.locator("#gaps blockquote").first.inner_text().startswith("“") and re.search(r"\(page \d+", page.locator("#gaps blockquote").first.inner_text())
    row = table.locator("tr", has_text="Neural Networks")
    if row.count():
        assert "GPT-4" not in row.first.inner_text()  # a sentence about a GPT-4 prompt is no evidence for Neural Networks
    context.close()


_CONTRAST = """() => {
  const lum = (c) => { const v = c.match(/[\\d.]+/g).slice(0, 3).map(Number).map((x) => { x /= 255; return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4); }); return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]; };
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
  const page = getComputedStyle(document.body), button = getComputedStyle(document.querySelector('#submit'));
  const muted = getComputedStyle(document.querySelector('p.lead'));
  return { button: ratio(button.color, button.backgroundColor), text: ratio(page.color, page.backgroundColor), muted: ratio(muted.color, page.backgroundColor) };
}"""


@pytest.mark.browser
@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_the_page_meets_aa_contrast_and_shows_keyboard_focus_in_both_colour_schemes(browser, tmp_path, scheme):
    process, url = _launch(tmp_path / "sessions")
    try:
        page = browser.new_page(color_scheme=scheme)
        page.goto(url)
        ratios = page.evaluate(_CONTRAST)
        assert all(value >= 4.5 for value in ratios.values()), (scheme, ratios)
        page.keyboard.press("Tab")
        outline = page.evaluate("() => { const s = getComputedStyle(document.activeElement); return [s.outlineStyle, parseFloat(s.outlineWidth)]; }")
        assert outline[0] != "none" and outline[1] >= 2, outline
    finally:
        process.terminate()


@pytest.mark.browser
def test_reduced_motion_removes_animation_and_transition_time(browser, tmp_path):
    process, url = _launch(tmp_path / "sessions")
    try:
        page = browser.new_page(reduced_motion="reduce")
        page.goto(url)
        assert page.evaluate("() => matchMedia('(prefers-reduced-motion: reduce)').matches")
        assert page.evaluate("() => parseFloat(getComputedStyle(document.querySelector('#submit')).transitionDuration) < 0.01")
    finally:
        process.terminate()


def test_a_due_paper_question_is_answered_in_the_review_list_by_typing_the_term(browser, rich):
    from backend import learner_profile, spaced_review

    url, tmp = rich
    context, page = open_page(browser, url)
    analyse(page)
    item = {"kind": "cloze", "prompt": "The _____ function turns scores into a probability distribution over the vocabulary.", "answer": "Softmax", "aliases": [],
            "quotation": "The softmax function turns scores into a probability distribution over the vocabulary.", "page_number": 3, "section": "2 Method", "paper": "A test paper"}
    learner_profile.record_quiz(tmp / "profiles" / "default.json", "paper~p-0123456789:1", "Softmax", "missed", spaced_review.now() - timedelta(days=2), paper_item=item)
    page.click("#reviewBtn")
    page.wait_for_selector("#reviewList button:has-text('Answer it')")
    page.click("#reviewList button:has-text('Answer it')")
    page.wait_for_selector("#reviewList input.reviewTyped")
    assert "A test paper, page 3" in page.locator("#reviewList").inner_text()
    page.fill("#reviewList input.reviewTyped", "softmax")
    page.click("#reviewList button:has-text('Check my answer')")
    page.wait_for_selector("#reviewList [role=status]:has-text('Correct')")
    assert "The paper says (page 3)" in page.locator("#reviewList [role=status]").inner_text()
    entry = learner_profile.load_full(tmp / "profiles" / "default.json")[0]["quiz"]["paper~p-0123456789:1"]
    assert entry["graded_attempts"] == 1 and entry["paper_item"]["answer"] == "Softmax"
    context.close()


def test_a_quoting_answer_lists_the_passages_it_quotes_as_citations(browser, plain):
    context, page = open_page(browser, plain)
    analyse(page, DPO)
    page.fill("#question", "What learning rate does DPO use?")
    page.click("#askBtn")
    page.wait_for_selector("#answers .card blockquote")
    card = page.locator("#answers .card").first
    assert "Quoted from the paper" in card.inner_text() and "(page 20, B DPO Implementation" in card.locator("blockquote").first.inner_text()
    context.close()


def test_an_equation_answer_lists_its_evidence_with_page_and_section(browser, plain):
    context, page = open_page(browser, plain)
    analyse(page, DPO)
    page.fill("#question", "What is equation 4?")
    page.click("#askBtn")
    page.wait_for_selector("#answers .card blockquote")
    card = page.locator("#answers .card").first
    assert "Evidence from the paper" in card.inner_text() and "(page 4, 4 Direct Preference Optimization" in card.locator("blockquote").first.inner_text()
    context.close()
