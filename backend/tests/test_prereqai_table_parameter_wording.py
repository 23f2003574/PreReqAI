"""Table parameters are found in any wording (19 Dec audit task 6): "How many layers does Mistral 7B have?", "How many attention heads does it use?" and "How large is its vocabulary?" retrieve the
settings-table row (n_layers, n_heads, vocab_size) first, quoted exactly with its page, as "What is the X?" always did; a question that names no settings row still retrieves prose."""
import pytest

from backend import retrieval
from backend.platform import platform
from backend.session import session_manager

pytestmark = pytest.mark.prereqai
PDF = "backend/prereqai_eval/heldout/pdfs/mistral-7b.pdf"


@pytest.fixture(scope="module")
def paper(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
        yield session_manager.get(platform.analyze(PDF)["session_id"]).paper


@pytest.mark.parametrize("question, row", [
    ("How many layers does Mistral 7B have?", "n_layers 32"),
    ("How many attention heads does it use?", "n_heads 32"),
    ("How large is its vocabulary?", "vocab_size 32000"),
    ("How many kv heads are there?", "n_kv_heads 8"),
    ("How big is the hidden dimension?", "hidden_dim 14336"),
    ("How long is the context length?", "context_len 8192"),
    ("What is the number of layers?", "n_layers 32"),
    ("What is the vocabulary size?", "vocab_size 32000"),
    ("How many heads does Mistral 7B use?", "n_heads 32"),
])
def test_a_numeric_question_retrieves_its_settings_row_first_with_exact_evidence(paper, question, row):
    first = retrieval.hybrid_search(paper, question)[0]
    assert first["kind"] == "table_row" and first["sentence"] == row and first["page_number"] == 2
    assert first["sentence"] in " ".join(page.text for page in paper.pages if page.page_number == first["page_number"]).replace("\n", " ")  # quoted from the page it cites


@pytest.mark.parametrize("question", ["How many layers do transformers have in general?", "How large is the sky?", "How many people wrote this?"])
def test_a_question_that_does_not_name_a_row_is_not_answered_with_one(paper, question):
    assert all(p.get("kind") != "table_row" for p in retrieval.hybrid_search(paper, question)[:1])


def test_wording_terms_only_complete_a_label_and_never_admit_a_row_alone(paper):
    assert retrieval._wording_terms("How large is it?") >= {"size"}
    assert retrieval.table_search(paper, "How large is it?") == []
