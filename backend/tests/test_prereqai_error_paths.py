"""Code scanning alerts 1 and 2 (28 Dec 2026): a server file path reaches no client, neither in the custom-concept list nor in an analysis failure's text."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.api.prerequisite_routes import _hide_server_path

pytestmark = pytest.mark.prereqai


def test_server_paths_in_an_error_are_replaced_but_the_upload_keeps_its_name():
    outcome = {"detail": "Failed to open '/tmp/up1/x.pdf' and read /srv/prereqai/cache/y.json; see /api/session and https://arxiv.org/abs/1706.03762", "error": {"message": r"cannot read C:\data\x.pdf now"}}
    hidden = _hide_server_path(outcome, "/tmp/up1/x.pdf", "my-paper.pdf")
    assert hidden["detail"] == "Failed to open 'my-paper.pdf' and read <path>; see /api/session and https://arxiv.org/abs/1706.03762"
    assert hidden["error"]["message"] == "cannot read <path> now"


def test_the_custom_concept_list_does_not_name_the_server_store(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_CUSTOM_CONCEPTS", str(tmp_path / "custom.json"))
    body = TestClient(app, base_url="http://localhost").get("/api/custom-concepts").json()
    assert "store" not in body and str(tmp_path) not in str(body)
