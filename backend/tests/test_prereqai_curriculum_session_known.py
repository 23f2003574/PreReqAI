"""A subject marked known in one paper's analysis is left out of a curriculum over several papers (24 Dec 2026 audit task 5): Neural Networks, known in the Mixtral session, was still
scheduled for 15 h because the DPO session needed it."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.session import session_manager

pytestmark = pytest.mark.prereqai
PDFS = "backend/prereqai_eval/benchmark/pdfs/{}.pdf"


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "sessions"))
    monkeypatch.delenv("PREREQAI_PROFILE_DIR", raising=False)
    return TestClient(app, base_url="http://localhost")


def _analyse(client, name):
    with open(PDFS.format(name), "rb") as handle:
        return client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]


def _curriculum(client, *sessions):
    return client.post("/api/curriculum", json={"session_ids": list(sessions), "today": "2026-12-23"}).json()


def test_a_subject_known_in_one_session_is_left_out_for_every_paper(client):
    mixtral, dpo = _analyse(client, "mixtral"), _analyse(client, "dpo")
    before = _curriculum(client, mixtral, dpo)
    assert client.post(f"/api/prerequisites/sessions/{mixtral}/known", params={"concept": "Neural Networks"}).status_code == 200
    after = _curriculum(client, mixtral, dpo)
    assert "Neural Networks" not in [s["concept"] for s in after["steps"]]
    excluded = {e["concept"]: e for e in after["excluded"]}
    assert excluded["Neural Networks"]["hours_saved"] == 15 and "marked known in the analysis of 'Mixtral of Experts'" in excluded["Neural Networks"]["reason"]
    assert after["hours"]["combined"] == round(before["hours"]["combined"] - 15, 2)


def test_the_known_mark_is_not_copied_into_the_other_session(client):
    mixtral, dpo = _analyse(client, "mixtral"), _analyse(client, "dpo")
    client.post(f"/api/prerequisites/sessions/{mixtral}/known", params={"concept": "Neural Networks"})
    _curriculum(client, mixtral, dpo)
    steps = [s["concept"] for s in session_manager.get(dpo).report["learning_plan"]]
    assert "Neural Networks" in steps


def test_without_known_marks_nothing_is_excluded(client):
    assert _curriculum(client, _analyse(client, "mixtral"), _analyse(client, "dpo"))["excluded"] == []
