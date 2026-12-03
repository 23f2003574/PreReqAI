"""The 'My data' panel in the page: present, wired to the learner-data API, and served under the nonce-only content security policy (the browser tests exercise it in Chromium)."""
import re
import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient

from backend.main import app

pytestmark = pytest.mark.prereqai


def _page():
    response = TestClient(app).get("/")
    assert response.status_code == 200
    return response


def test_the_panel_is_served_with_the_nonce_and_no_inline_handlers():
    response = _page()
    nonce = re.search(r"script-src 'nonce-([^']+)'", response.headers["content-security-policy"]).group(1)
    html = response.text
    assert f'<script nonce="{nonce}"' in html and not re.search(r"\son(click|input|change)=", html)
    for element in ('id="mydata"', 'id="exportMine"', 'id="eraseStart"', 'id="eraseConfirm"', 'id="eraseGo"', 'id="eraseCancel"', 'id="mydataMsg"'):
        assert element in html
    assert html.count("<script") == 1  # one nonce-carrying script: the panel added none


def test_the_script_calls_only_the_learner_data_endpoints_and_asks_for_a_typed_word():
    html = _page().text
    assert "/api/me/export" in html and "/api/me/data?confirm=true" in html and '!== "ERASE"' in html
    assert "loadHistory();" in html.split("$(\"eraseGo\").addEventListener")[1] and 'sessionStorage.removeItem("prereqaiToken")' in html


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_the_page_script_still_parses(tmp_path):
    script = re.search(r"<script[^>]*>(.*)</script>", _page().text, re.S).group(1)
    path = tmp_path / "page.js"
    path.write_text(script, encoding="utf-8")
    assert subprocess.run(["node", "--check", str(path)], capture_output=True, text=True, timeout=60).returncode == 0
