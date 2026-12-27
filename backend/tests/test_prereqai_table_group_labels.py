"""Continuation rows of a grouped table keep their model family (audit 27 Dec 2026): chain-of-thought Table 2 prints "PaLM 8B" then "62B" and "540B" (and "LaMDA 420M" then
"2B" ... "137B"), so "What does LaMDA 540B score on GSM8K?" got PaLM 540B's figures and "PaLM 137B" got LaMDA's."""
import pytest
from fastapi.testclient import TestClient

from backend.evidence import table_row_passages, verify_table_row
from backend.main import app
from backend.session import session_manager

pytestmark = pytest.mark.prereqai


@pytest.fixture(scope="module")
def sessions(tmp_path_factory):
    patch = pytest.MonkeyPatch()
    patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
    patch.delenv("PREREQAI_PROFILE_DIR", raising=False)
    client = TestClient(app, base_url="http://localhost")
    found = {}
    for name in ("chain-of-thought", "mixtral"):
        with open(f"backend/prereqai_eval/benchmark/pdfs/{name}.pdf", "rb") as handle:
            found[name] = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]
    yield client, found
    patch.undo()


def _ask(sessions, paper, question):
    client, found = sessions
    return client.post(f"/api/session/{found[paper]}/question", json={"question": question}).json()["responses"][0]["answer"]


def _labels(sessions, paper, table="2"):
    found = sessions[1]
    rows = [row for row in table_row_passages(session_manager.get(found[paper]).paper) if row["table"] == table]
    return rows, [row["row_label"] for row in rows]


def test_size_only_rows_take_the_family_above_them(sessions):
    rows, labels = _labels(sessions, "chain-of-thought")
    assert labels[:6] == ["UL2 20B", "LaMDA 420M", "LaMDA 2B", "LaMDA 8B", "LaMDA 68B", "LaMDA 137B"] and labels[-3:] == ["PaLM 8B", "PaLM 62B", "PaLM 540B"]
    paper = session_manager.get(sessions[1]["chain-of-thought"]).paper
    assert all(verify_table_row(paper, row) for row in rows) and rows[-1]["cells"][0] == "540B"  # the printed cell is still what the page check reads


@pytest.mark.parametrize("question, row", [("What does PaLM 540B score on GSM8K?", "row PaLM 540B"), ("What does LaMDA 137B score on GSM8K?", "row LaMDA 137B")])
def test_each_family_gets_its_own_row(sessions, question, row):
    assert f"{row}, column GSM8K" in _ask(sessions, "chain-of-thought", question)


@pytest.mark.parametrize("question", ["What does LaMDA 540B score on GSM8K?", "What does PaLM 137B score on GSM8K?"])
def test_a_size_of_another_family_gets_no_figure(sessions, question):
    answer = _ask(sessions, "chain-of-thought", question)
    assert ", row " not in answer and not answer.startswith(("17.9", "6.5"))


def test_mixtral_labels_are_unchanged(sessions):
    assert _labels(sessions, "mixtral")[1] == ["LLaMA 2 7B", "LLaMA 2 13B", "LLaMA 1 33B", "LLaMA 2 70B", "Mistral 7B", "Mixtral 8x7B"]
