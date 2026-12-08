"""Remediation items are typed: a missed question to review, or the correction of a belief the learner chose repeatedly (it has no question or answer)."""
import pytest
from fastapi.testclient import TestClient

from backend.api.schemas import Adaptive, RemediationCorrection, RemediationQuestion
from backend.main import app
from backend.tutor import misconceptions

pytestmark = pytest.mark.prereqai
PAGE = open("backend/web/index.html", encoding="utf-8").read()


def test_correction_items_are_a_distinct_typed_shape_in_the_schema():
    schema = Adaptive.model_json_schema()
    assert {"RemediationQuestion", "RemediationCorrection"} <= set(schema["$defs"])
    assert RemediationCorrection(misconception_id="a", misconception="m", correction="c").kind == "correction"
    assert "answer" not in RemediationCorrection.model_fields and "question" not in RemediationCorrection.model_fields
    assert RemediationQuestion.model_fields["answer"].is_required()


def test_repeated_misconception_gives_a_validated_correction_item_first(tmp_path, monkeypatch):
    for name, folder in (("SESSION", "s"), ("PROFILE", "p"), ("CACHE", "c")):
        monkeypatch.setenv(f"PREREQAI_{name}_DIR", str(tmp_path / folder))
    client = TestClient(app, base_url="http://localhost")
    sid = client.post("/api/prerequisites/analyze", files={"paper": ("d.pdf", open("backend/prereqai_eval/benchmark/pdfs/dpo.pdf", "rb"), "application/pdf")}).json()["session_id"]
    texts = {record["text"] for record in misconceptions.BY_ID.values()}
    for _ in range(4):
        question = client.get(f"/api/session/{sid}/diagnostic/question", params={"concept": "Markov Decision Process"}).json()
        pick = next((i for i, option in enumerate(question["options"]) if option in texts), None)
        if pick is not None:
            client.post(f"/api/session/{sid}/diagnostic/answer", json={"question_id": question["question_id"], "choice": pick, "confidence": "medium"})
    plan = client.get(f"/api/session/{sid}/adaptive-plan").json()
    items = plan["remediation"]["Markov Decision Process"]
    assert items[0]["kind"] == "correction" and items[0]["correction"] and "question" not in items[0]
    assert all(item["kind"] in ("correction", "question") for item in items) and any(item["kind"] == "question" for item in items)
    RemediationCorrection(**items[0])  # the body matches its model


def test_the_page_renders_each_kind_and_never_concatenates_a_missing_field():
    block = PAGE[PAGE.index("body.remediation[a.concept]"):][:1400]
    assert 'item.kind === "correction"' in block and "item.correction" in block and "item.misconception" in block
    assert '"Review: " + item.question + " " + item.answer' not in PAGE
