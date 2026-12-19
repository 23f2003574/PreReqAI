"""Paper symbols are linked to their prose names by the paper's own words (19 Dec audit task 10): "What is the KL coefficient used by DPO?" and "What is the beta used in DPO experiments?" retrieve a
sentence that gives β its value first, and the link comes only from the paper's own definitions and explanatory prose (the glossary), never from a word list that knows β is a coefficient."""
import pytest

from backend import retrieval
from backend.parsing.equation_links import symbol_glossary
from backend.platform import platform
from backend.session import session_manager

pytestmark = pytest.mark.prereqai


@pytest.fixture(scope="module")
def papers(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
        yield {name: session_manager.get(platform.analyze(f"backend/prereqai_eval/benchmark/pdfs/{name}.pdf")["session_id"]).paper for name in ("dpo", "mixtral")}


@pytest.mark.parametrize("question", ["What is the KL coefficient used by DPO?", "What is the beta used in DPO experiments?", "What value of beta was used?"])
def test_a_question_about_beta_or_what_the_paper_ties_to_beta_ranks_a_beta_value_first(papers, question):
    first = retrieval.hybrid_search(papers["dpo"], question)[0]
    assert "β =" in first["sentence"] and first["page_number"] == 20


def test_the_link_is_read_from_the_papers_own_prose(papers):
    symbols = retrieval._index(papers["dpo"])["symbols"]
    assert "kl" in symbols["beta"] and "parameter" in symbols["beta"]  # "scaled by β ... the strength of the KL constraint", "β is a parameter controlling ..."
    assert retrieval._index(papers["mixtral"])["symbols"] == {}  # a paper that defines no symbol links none
    assert "beta" not in {w for group in retrieval.SYNONYMS for w in group}  # no built-in word list ties "coefficient" to beta


def test_a_term_the_paper_never_puts_beside_a_symbol_does_not_link_to_it(papers):
    question = "What is the learning rate used in DPO?"
    assert retrieval._symbol_expansion(question, retrieval._query(papers["dpo"], question), retrieval._index(papers["dpo"])["symbols"]) == {}
    assert "learning rate of 1e-6" in retrieval.hybrid_search(papers["dpo"], question)[0]["sentence"]


def test_the_glossary_reads_definitions_and_roles_and_nothing_else():
    found = symbol_glossary(["where β is a parameter controlling the deviation from the base reference policy.", "The loss is scaled by γ, accounting for the strength of the KL constraint.",
                             "We use λ = 0.5 and the optimizer is Adam.", "Here x is a prompt."])
    assert "parameter controlling" in found["β"][0] and "KL" in found["γ"][0] and "λ" not in found and "x" not in found
