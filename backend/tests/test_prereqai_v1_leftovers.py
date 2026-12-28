"""Small gaps left at v1 (28 Dec 2026): server paths in store warnings and in folder names with spaces, results tables captioned "settings", and settings held as words."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.api.prerequisite_routes import _hide_server_path
from backend.main import app
from backend.tutor.rule_based_tutor import RuleBasedTutor

pytestmark = pytest.mark.prereqai


def test_a_corrupted_store_is_reported_without_its_path(tmp_path, monkeypatch):
    store = tmp_path / "custom.json"
    store.write_text("{broken")
    monkeypatch.setenv("PREREQAI_CUSTOM_CONCEPTS", str(store))
    client = TestClient(app, base_url="http://localhost")
    listed = client.get("/api/custom-concepts")
    added = client.post("/api/custom-concepts", json={"name": "Quantum Walk"})
    assert "the custom concept store was not used" in listed.json()["warnings"][0] and added.status_code == 422
    assert str(tmp_path) not in listed.text + added.text


@pytest.mark.parametrize("text, hidden", [
    ("cannot open '/home/some one/my files/x.json' now", "cannot open '<path>' now"),
    ("cannot open /home/some one/x.json now", "cannot open <path> now"),
    (r"cannot open C:\Users\Some One\x.json now", "cannot open <path> now"),
    ("read /srv/a/x.json and docs/usage.md", "read <path> and docs/usage.md"),
    ("use and/or 5/6 of '/api/session' at https://arxiv.org/abs/1706.03762", "use and/or 5/6 of '/api/session' at https://arxiv.org/abs/1706.03762"),
])
def test_paths_with_spaces_are_hidden_whole(text, hidden):
    assert _hide_server_path({"detail": text}, "/tmp/none/upload.pdf", "paper.pdf")["detail"] == hidden


def _paper(caption, rows):
    table = SimpleNamespace(rows=rows, label="1", caption=caption, detected=True, row_provenance=None, page_number=1)
    return SimpleNamespace(tables=[table], pages=[SimpleNamespace(page_number=1, text=caption + " " + " ".join(c for row in rows for c in row))])


SETTINGS = _paper("Table 1: Experimental Hyper-parameters", [["Hyper-parameter", "Sim Linear", "WHAS"], ["Optimizer", "sgd", "adam"], ["Activation", "SELU", "ReLU"], ["Dropout", "0.375", "0.147"], ["Momentum", "0.906", "0.863"]])
RESULTS = _paper("Table 1: Accuracy under different hyper-parameter settings.", [["Model", "MNLI"], ["Alpha", "81.0"], ["Beta", "88.5"], ["Gamma", "84.2"]])


def test_models_compared_under_settings_are_ranked_and_settings_are_not():
    assert RuleBasedTutor._table_value_answer(RESULTS, "Which model is best on MNLI?").startswith("Beta is highest on MNLI")
    assert not RuleBasedTutor._table_value_answer(SETTINGS, "Which method is best on WHAS?")


@pytest.mark.parametrize("question, answer", [
    ("What optimizer was used for WHAS?", "adam: Table 1 (page 1), row Optimizer, column WHAS."),
    ("What activation was used for Sim Linear?", "SELU: Table 1 (page 1), row Activation, column Sim Linear."),
    ("What optimizer was used for METABRIC?", ""),
    ("What optimizer was used?", ""),
    ("Which scheduler was used for WHAS?", ""),
])
def test_a_setting_held_as_a_word_is_answered_only_from_its_own_cell(question, answer):
    assert RuleBasedTutor._table_word_answer(SETTINGS, question) == answer
