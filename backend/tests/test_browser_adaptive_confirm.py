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


def test_a_subject_planned_again_can_be_put_back_and_adapted_again_from_the_page(page):  # noqa: F811
    page.fill("#known", "Linear Algebra")
    analyse(page)
    answers = page.evaluate("""async () => {
      const sid = (await (await fetch('/api/session')).json()).sessions[0].session_id, seen = [];
      for (let i = 0; i < 6; i++) {
        const q = await (await fetch('/api/session/' + sid + '/diagnostic/question?concept=Linear%20Algebra')).json();
        await new Promise(done => setTimeout(done, 3200));  // slower than the rapid-guess rule
        const send = choice => fetch('/api/session/' + sid + '/diagnostic/answer', { method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ question_id: q.question_id, choice: choice, confidence: 'high' }) });
        const verdict = (await (await send(i % q.options.length)).json()).verdict;
        seen.push(verdict.correct);
        if (seen.filter(correct => !correct).length >= 3) break;
      }
      return seen;
    }""")
    assert answers.count(False) >= 2
    page.evaluate("adShowPlan()")
    card = page.locator("#adPlan .card", has_text="Linear Algebra: 0 h to")
    card.get_by_role("button", name="Keep my original hours").click()
    page.wait_for_selector("#adPlan .card:has-text('changed back by you')")
    assert "Linear Algebra: 0 h to 0 h" in page.locator("#adPlan").inner_text() and page.locator("#adMsg").inner_text() == ""
    page.locator("#adPlan .card", has_text="Linear Algebra: 0 h to 0 h").get_by_role("button", name="Adapt this step again").click()
    page.wait_for_function("!document.querySelector('#adPlan').innerText.includes('changed back by you')")
    assert "Linear Algebra: 0 h to 12 h" in page.locator("#adPlan").inner_text()


def test_a_studied_subject_that_answers_call_back_is_shown_as_planned_again(page):  # noqa: F811
    analyse(page)
    concept = page.evaluate("""async () => {
      const sid = (await (await fetch('/api/session')).json()).sessions[0].session_id;
      const name = (await (await fetch('/api/session/' + sid)).json()).study_progress[0].concept;
      await fetch('/api/prerequisites/sessions/' + sid + '/studied?concept=' + encodeURIComponent(name), { method: 'POST' });
      for (let i = 0; i < 6; i++) {
        const q = await (await fetch('/api/session/' + sid + '/diagnostic/question?concept=' + encodeURIComponent(name))).json();
        await new Promise(done => setTimeout(done, 3200));  // slower than the rapid-guess rule
        const answer = await (await fetch('/api/session/' + sid + '/diagnostic/answer', { method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ question_id: q.question_id, choice: 0, confidence: 'high' }) })).json();
        if (!answer.verdict.correct && i >= 2) {
          const plan = await (await fetch('/api/session/' + sid + '/adaptive-plan')).json();
          if (plan.adjustments.some(a => a.concept === name && a.action === 'reinstate')) break;
        }
      }
      return name;
    }""")
    page.evaluate("adShowPlan()")
    page.wait_for_selector("#adPlan .card:has-text('marked this studied')")
    assert concept in page.locator("#adPlan .card", has_text="marked this studied").inner_text()
    # 24 Dec 2026: the page's preparation figure follows the adapted plan (the hours the calendar and the plan file give), not the plan before the answers
    after = page.evaluate("async () => { const sid = (await (await fetch('/api/session')).json()).sessions[0].session_id; return (await (await fetch('/api/session/' + sid + '/adaptive-plan')).json()).hours_after; }")
    page.wait_for_function("h => document.querySelector('#meta').innerText.includes(h + ' h left')", arg=after)
