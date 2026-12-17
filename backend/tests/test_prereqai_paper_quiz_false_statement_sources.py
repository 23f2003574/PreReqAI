"""Paper-quiz true/false items come from the paper's content, and a false item is not given away by its capitals (17 Dec audit task 10): no item from front matter, author
contributions, acknowledgements, a title or byline line, or a run-in "Label:" lead-in; a substituted name takes the case of the span it replaces."""
import glob
import os

import pytest

from backend.platform import platform
from backend.session import session_manager
from backend.tutor import paper_quiz

pytestmark = pytest.mark.prereqai
PDFS = sorted(glob.glob("backend/prereqai_eval/*/pdfs/*.pdf")) + ["examples/prerequisites/sample-paper.pdf"]


@pytest.fixture(scope="module")
def sessions(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
        yield {path: platform.analyze(path)["session_id"] for path in PDFS}


def _swap(original, altered):
    """(replaced span, inserted text) between a sentence and its altered copy."""
    start = 0
    while start < min(len(original), len(altered)) and original[start] == altered[start]:
        start += 1
    end = 0
    while end < min(len(original), len(altered)) - start and original[-1 - end] == altered[-1 - end]:
        end += 1
    return original[start:len(original) - end], altered[start:len(altered) - end]


def test_every_bundled_paper_keeps_true_and_false_items_from_content_sentences_only(sessions):
    for path, sid in sessions.items():
        session = session_manager.get(sid)
        claims = [q for q in paper_quiz.build_comprehension(session) if q["kind"] == "claim"]
        for q in [*claims, *paper_quiz.build(session)]:
            assert not paper_quiz._NOT_CONTENT.search(q["section"] or ""), (path, q["section"])
            assert not paper_quiz.metadata_sentence(session, {"sentence": q["quotation"], "section": q["section"]}), (path, q["quotation"][:80])
        answers = {q["answer"] for q in claims}
        assert answers == {"true", "false"}, (os.path.basename(path), answers)  # at least one true and one false item on every paper
        for q in claims:
            if q["answer"] != "false":
                continue
            original = " ".join(q["quotation"].split())
            span, inserted = _swap(original, q["prompt"].split(": ", 1)[1])
            if span.islower():  # a lower-case slot gets a lower-case name, except a word the paper itself only writes capitalised ("Bradley-Terry")
                text = " ".join(" ".join(p.text.split()) for p in session.paper.pages)
                assert paper_quiz._cased(inserted, span, False, text) == inserted and not inserted[:1].isupper() or paper_quiz._cased(inserted.split()[0], "x", False, text)[:1].isupper(), (path, span, inserted)


def test_metadata_sentences_and_lead_ins_are_recognised():
    session = type("S", (), {})()
    session.paper = type("P", (), {})()
    session.paper.metadata = type("M", (), {"title": "GQA: Training Generalized Multi-Query Transformer Models from Multi-Head Checkpoints", "author": "Joshua Ainslie, James Lee-Thorp"})()

    def bad(sentence, section="Introduction"):
        return paper_quiz.metadata_sentence(session, {"sentence": sentence, "section": section})
    assert bad("Reward Model: The core RL infrastructure was built by Andy Jones and Kamal Ndousse.")
    assert bad("Reward Modelling Phase: In the second phase the SFT model is prompted with prompts x to produce pairs of answers.")
    assert bad("Training Generalized Multi-Query Transformer Models from Multi-Head Checkpoints Joshua Ainslie Google Research")
    assert bad("We thank Joshua Ainslie for many helpful discussions about the experiments in this work.")
    assert bad("Fine-tuning For fine-tuning, we use a constant learning rate of 0.001 and batch size 128.")
    for section in ("Front Matter", "Author Contributions", "Acknowledgements", "7 Acknowledgments", "Contributions", "References"):
        assert bad("Multi-query attention uses a single key-value head for all of the query heads.", section), section
    assert not bad("Multi-query attention uses a single key-value head for all of the query heads.", "2.2 Grouped-query attention")
    assert not bad("In this setting, the ratio of 2:1 is used for every query group in the model.")


def test_a_substituted_name_takes_the_case_of_the_span_it_replaces():
    assert paper_quiz._cased("Large Language Model", "router", False) == "large language model"
    assert paper_quiz._cased("Fine-Tuning", "self-attention", False) == "fine-tuning"
    assert paper_quiz._cased("Fine-Tuning", "Attention", True) == "Fine-tuning"
    assert paper_quiz._cased("Proximal Policy Optimization", "Reward Modelling", False) == "Proximal Policy Optimization"  # a Title-Case span keeps the name's own case
    assert paper_quiz._cased("Retrieval Augmented Generation (RAG) with GPT-3", "router", False) == "retrieval augmented generation (RAG) with GPT-3"
    assert paper_quiz._cased("Bradley-Terry Model", "reinforcement learning", False, "the Bradley-Terry model, as Bradley-Terry shows") == "Bradley-Terry model"
    assert paper_quiz._cased("Large Language Model", "GQA", False) is None and paper_quiz._cased("Large Language Model", "MoE", False) is None  # an acronym slot is not used
    assert paper_quiz._cased("Attention", "fine-tuned", False) is None  # a verb form
