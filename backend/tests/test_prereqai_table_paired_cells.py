"""A cell with one value per sub-column keeps the values apart (audit 27 Dec 2026): chain-of-thought Table 2 prints "standard CoT" under each benchmark, and "What does PaLM 540B
score on GSM8K?" answered "17.9 56.9". The values now come with their conditions; when the sub-columns cannot be read the answer says how many unlabelled values there are."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.evidence import _subheaders
from backend.main import app
from backend.tutor.rule_based_tutor import RuleBasedTutor

pytestmark = pytest.mark.prereqai


@pytest.fixture(scope="module")
def ask(tmp_path_factory):
    patch = pytest.MonkeyPatch()
    patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
    patch.delenv("PREREQAI_PROFILE_DIR", raising=False)
    client = TestClient(app, base_url="http://localhost")
    sessions = {}
    for name in ("chain-of-thought", "mixtral"):
        with open(f"backend/prereqai_eval/benchmark/pdfs/{name}.pdf", "rb") as handle:
            sessions[name] = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]
    yield lambda paper, question: client.post(f"/api/session/{sessions[paper]}/question", json={"question": question}).json()["responses"][0]["answer"]
    patch.undo()


def test_each_value_comes_with_its_condition(ask):
    answer = ask("chain-of-thought", "What does PaLM 540B score on GSM8K?")
    assert answer.startswith("17.9 (standard) and 56.9 (CoT): Table 2 (page 21), row PaLM 540B, column GSM8K.") and "GSM8K (standard / CoT): 17.9 56.9" in answer


def test_single_value_cells_are_unchanged(ask):
    assert ask("mixtral", "What is the MMLU score of Mixtral 8x7B?").startswith("70.6%: Table 2 (page 4), row Mixtral 8x7B, column MMLU.")


def test_unreadable_sub_columns_are_called_unlabelled(monkeypatch):
    from backend import retrieval

    row = {"passage_id": "p-x", "sentence": "Table 9 (t) row PaLM 540B: GSM8K: 17.9 56.9", "page_number": 3, "section": "Table 9", "table": "9", "row_label": "PaLM 540B",
           "headers": ["Model", "GSM8K"], "cells": ["540B", "17.9 56.9"], "values": {}}
    monkeypatch.setattr(retrieval, "table_search", lambda paper, question, limit=4: [row])
    answer = RuleBasedTutor._table_value_answer(SimpleNamespace(), "What does PaLM 540B score on GSM8K?")
    assert answer.startswith("2 values, 17.9, 56.9, whose sub-columns the table extraction could not identify: Table 9")


def test_the_sub_header_row_is_read_only_when_it_repeats():
    header = ["", "GSM8K", "SVAMP"]
    assert _subheaders(header, ["Model", "standard CoT standard CoT", ""]) == {"GSM8K": ["standard", "CoT"], "SVAMP": ["standard", "CoT"]}
    assert _subheaders(header, ["Model", "standard CoT", ""]) == {}  # one name per column: not two sub-columns
    assert _subheaders(header, ["PaLM", "17.9 56.9", "69.4 79.0"]) == {}  # a data row
