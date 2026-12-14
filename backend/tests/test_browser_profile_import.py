"""A learner can import an exported profile from the page. POST /api/profiles/{name}/import had no control (14 Dec 2026 audit), so moving to another device needed a hand-made HTTP request.
The test exports a real profile, imports it under a new name, is refused when the name is taken, and overwrites only after ticking "replace"."""
import json

import pytest

from backend.tests.test_browser_web_workflow import analyse, browser, lone_server  # noqa: F401  (the module's real-server launcher and Chromium fixtures)

pytestmark = pytest.mark.browser


def test_a_learner_imports_an_exported_profile_and_is_asked_before_overwriting(browser, lone_server, tmp_path):  # noqa: F811
    url, server_dir = lone_server
    context = browser.new_context(viewport={"width": 1100, "height": 1800}, bypass_csp=True)
    page = context.new_page()
    page.set_default_timeout(15000)
    page.goto(url)
    page.fill("#profile", "me")
    analyse(page, known="Linear Algebra")
    exported = page.evaluate("async () => await (await fetch('/api/profiles/me/export')).text()")
    assert "Linear Algebra" in exported
    document = tmp_path / "me.prereqai-profile.json"
    document.write_text(exported, encoding="utf-8")

    page.fill("#profile", "laptop")
    page.click("#profileImport")
    page.wait_for_selector("#profileMsg:has-text('Choose an exported profile file first')")
    page.set_input_files("#profileImportFile", str(document))
    page.click("#profileImport")
    page.wait_for_selector("#profileMsg:has-text('Imported into laptop')")
    assert "Linear Algebra" in json.loads((server_dir / "profiles" / "laptop.json").read_text(encoding="utf-8"))["known"]

    page.click("#profileImport")
    page.wait_for_selector("#profileMsg:has-text('already exists')")
    page.check("#profileImportReplace")
    page.click("#profileImport")
    page.wait_for_selector("#profileMsg:has-text('Imported into laptop')")
    context.close()
