"""A curriculum over several papers never schedules a subject before what it needs (24 Dec 2026 audit task 4): Mixtral + DPO put Optimization, Neural Networks and Large Language Model in
DPO's part and Linear Algebra, which they need, later in Mixtral's."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.adaptive_plan import _upstream
from backend.curriculum import _foundations_first
from backend.main import app

pytestmark = pytest.mark.prereqai
PDFS = "backend/prereqai_eval/benchmark/pdfs/{}.pdf"


def violations(order):
    return [(a, b) for i, a in enumerate(order) for b in order[i + 1:] if b in _upstream(a)]


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "sessions"))
    monkeypatch.delenv("PREREQAI_PROFILE_DIR", raising=False)
    return TestClient(app, base_url="http://localhost")


def _analyse(client, name):
    with open(PDFS.format(name), "rb") as handle:
        return client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]


def test_the_real_pair_has_no_order_violation_and_says_what_moved(client):
    body = client.post("/api/curriculum", json={"session_ids": [_analyse(client, "mixtral"), _analyse(client, "dpo")], "today": "2026-12-23"}).json()
    order = [s["concept"] for s in body["steps"]]
    assert violations(order) == []
    assert order.index("Linear Algebra") < min(order.index(n) for n in ("Optimization", "Neural Networks", "Large Language Model"))
    first, second = body["papers"]
    assert "Linear Algebra" in first["new_prerequisites"] and "Linear Algebra" not in second["new_prerequisites"]
    assert "Linear Algebra (from paper 2) is studied here first" in first["reason"] and "Linear Algebra is studied earlier, with paper 1" in second["reason"]
    assert round(sum(p["extra_hours"] for p in body["papers"]), 2) == body["hours"]["combined"]
    assert [s["concept"] for s in body["calendar"]["days"][0]["items"]][0] == order[0]


def _paper(position, names):
    return {"position": position, "new_prerequisites": list(names), "extra_hours": float(len(names)), "reason": f"Paper {position}."}


def test_three_papers_keep_their_order_and_only_needed_steps_move():
    blocks = [["Calculus", "Neural Networks"], ["Probability", "Statistics"], ["Linear Algebra", "Graphs"]]
    order = [SimpleNamespace(concept=n, estimated_hours=1.0) for block in blocks for n in block]
    papers = [_paper(i + 1, block) for i, block in enumerate(blocks)]
    result = [s.concept for s in _foundations_first(order, papers)]
    assert violations(result) == []
    assert result == ["Calculus", "Linear Algebra", "Neural Networks", "Probability", "Statistics", "Graphs"]
    assert papers[0]["new_prerequisites"] == ["Calculus", "Linear Algebra", "Neural Networks"] and papers[0]["extra_hours"] == 3.0
    assert papers[2]["new_prerequisites"] == ["Graphs"] and papers[2]["extra_hours"] == 1.0


def test_an_order_that_already_follows_the_graph_is_unchanged():
    order = [SimpleNamespace(concept=n, estimated_hours=1.0) for n in ("Linear Algebra", "Calculus", "Neural Networks", "Attention")]
    papers = [_paper(1, ["Linear Algebra", "Calculus"]), _paper(2, ["Neural Networks", "Attention"])]
    assert [s.concept for s in _foundations_first(order, papers)] == ["Linear Algebra", "Calculus", "Neural Networks", "Attention"]
    assert papers[1]["reason"] == "Paper 2."
