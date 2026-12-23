"""A question about a setting's value is answered only by a sentence that names that setting and gives a value (24 Dec 2026 audit task 8): "What is the batch size?" of Mixtral, which
states none, quoted "a context size of 32k tokens" and "low batch-sizes" as if they answered it."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.platform import platform
from backend.session import session_manager
from backend.tutor.grounding import asked_setting, names_setting

pytestmark = pytest.mark.prereqai


@pytest.fixture
def ask(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path))
    monkeypatch.delenv("PREREQAI_TUTOR_PROVIDER", raising=False)
    session_manager.sessions.clear()
    made = {}

    def run(name, question):
        if name not in made:
            made[name] = platform.analyze(f"backend/prereqai_eval/benchmark/pdfs/{name}.pdf")["session_id"]
        return TestClient(app, base_url="http://localhost").post(f"/api/session/{made[name]}/question", json={"question": question}).json()["responses"][0]
    yield run
    session_manager.sessions.clear()


def test_a_setting_the_paper_never_states_is_not_answered_with_another_setting(ask):
    answer = ask("mixtral", "What is the batch size?")
    assert not answer.get("citations") and "32k" not in answer["answer"] and "context size" not in answer["answer"]


def test_a_stated_batch_size_is_still_quoted(ask):
    answer = ask("dpo", "What batch size is used?")
    assert any("batch size of 64" in c["quote"] for c in answer["citations"])


def test_the_context_length_is_still_answered_from_the_table_or_the_text(ask):
    answer = ask("mixtral", "What is the context length of Mixtral?")
    assert answer["citations"] and all(names_setting(c["quote"], ("context", "size")) for c in answer["citations"])
    assert any("32768" in c["quote"] or "32k" in c["quote"] for c in answer["citations"])


@pytest.mark.parametrize("question,setting", [("What is the batch size?", ("batch", "size")), ("What learning rate is used?", ("learning", "rate")),
                                              ("What is the context length?", ("context", "size")), ("What is attention?", None), ("How many experts are active per token?", None)])
def test_the_asked_setting_is_read_from_the_question(question, setting):
    assert asked_setting(question) == setting


@pytest.mark.parametrize("sentence,named", [("we use a batch size of 64", True), ("batch-size 64", True), ("context_len 32768", True), ("a context window of 4096 tokens", True),
                                            ("Mixtral was trained with a context size of 32k tokens", False), ("higher throughput at large batches", False)])
def test_only_the_setting_itself_counts(sentence, named):
    assert names_setting(sentence, ("batch", "size") if "batch" in sentence or "context size" in sentence else ("context", "size")) is named


def test_a_shortened_setting_name_in_a_table_row_counts():
    assert names_setting("vocab_size 32000", ("vocabulary", "size")) and not names_setting("sliding_window 4096", ("vocabulary", "size"))
