"""What a section says is quoted from its prose (24 Dec 2026 audit task 7): section summaries and passage search quoted figure captions ("Figure 8: Text samples ...", "Table 2: Comparing
human and GPT-4 win rates ...") and a figure's own labels ("Standard Prompting Model Output Model Input") as the paper's words. Captions still answer "What does Figure N show?"."""
import pytest
from fastapi.testclient import TestClient

from backend.evidence import figure_text
from backend.main import app
from backend.platform import platform
from backend.session import session_manager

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
        response = TestClient(app, base_url="http://localhost").post(f"/api/session/{made[name]}/question", json={"question": question}).json()["responses"][0]
        return response["answer"], response.get("citations") or []
    yield run
    session_manager.sessions.clear()


@pytest.mark.parametrize("name,question", [("mixtral", "What are the conclusions?"), ("mixtral", "Summarize the results section"), ("dpo", "What does the discussion section say?"),
                                           ("dpo", "What does the conclusion say?"), ("chain-of-thought", "Which models are used?"), ("chain-of-thought", "What is the abstract about?")])
def test_no_caption_or_figure_label_is_quoted_as_prose(ask, name, question):
    _, citations = ask(name, question)
    assert citations and not any(figure_text(c["quote"]) for c in citations), [c["quote"] for c in citations]


@pytest.mark.parametrize("name,question,caption", [("dpo", "What does Table 2 show?", "Table 2:"), ("mixtral", "What does Figure 8 show?", "Figure 8:")])
def test_numbered_figures_and_tables_still_cite_their_captions(ask, name, question, caption):
    _, citations = ask(name, question)
    assert any(c["quote"].startswith(caption) for c in citations)


def test_the_closing_discussion_keeps_its_prose(ask):
    _, citations = ask("dpo", "What does the conclusion say?")
    assert any("Humans agree with GPT-4" in c["quote"] or "Learning from preferences" in c["quote"] for c in citations)


@pytest.mark.parametrize("text,expected", [("Standard Prompting Model Output Model Input", True), ("(Correct) 540B Model Output 540B Model Output 540B Model Output", True),
                                           ("Figure 8: Text samples where each token is colored.", True), ("We use Adam.", False), ("She cut the wire into 6 inch pieces.", False),
                                           ("Mixtral outperforms Llama 2 70B on most benchmarks.", False)])
def test_figure_text_is_told_from_short_prose(text, expected):
    assert figure_text(text) is expected
