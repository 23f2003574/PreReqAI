"""Numeric questions find the sentence that states the value (18 Dec audit task 5): "How many total parameters does Mixtral have?" quoted definitional sentences although the abstract says "47B
parameters", because a number with a unit suffix ("47B") was not counted next to its noun and a figure caption outranked the sentence that holds the number."""
import os

import pytest

from backend import retrieval
from backend.platform import platform
from backend.session import session_manager
from backend.tutor.grounding import verified_passages


@pytest.fixture(scope="module")
def papers(tmp_path_factory):
    patch = pytest.MonkeyPatch()
    patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))  # restored below: a module fixture must not leave the folder set for other test files
    out = {}
    for name, folder in (("mixtral", "benchmark"), ("mistral-7b", "heldout"), ("gqa", "heldout")):
        out[name] = session_manager.get(platform.analyze(f"backend/prereqai_eval/{folder}/pdfs/{name}.pdf")["session_id"]).paper
    patch.undo()
    return out


def top(papers, name, question, n=3):
    return [" ".join(p["sentence"].split()) for p in verified_passages(papers[name], question)[:n]]


def test_a_number_with_a_unit_suffix_counts_next_to_its_noun():
    assert [m for m in retrieval._COUNTED_UNIT.findall("it has 47B parameters and 32k tokens and 8 groups")] == ["parameters", "tokens", "groups"]
    assert retrieval._COUNTED_UNIT.findall("13B active parameters") == ["active"]


def test_sentences_without_a_value_rank_lower_but_labels_do_not_count_as_values():
    assert retrieval.states_a_value("It has 47B parameters.") and retrieval.states_a_value("Two experts are used.")
    assert not retrieval.states_a_value("Figure 1: Mixture of Experts Layer.") and not retrieval.states_a_value("See Table 3 and [11].")


def test_the_total_parameter_count_is_quoted_first_and_the_active_count_for_the_active_question(papers):
    total = top(papers, "mixtral", "How many total parameters does Mixtral have?")
    assert any("47B parameters" in s for s in total[:2])
    active = top(papers, "mixtral", "How many active parameters does Mixtral use per token?")
    assert any("13B active parameters" in s for s in active[:2])


def test_the_number_of_experts_per_layer_is_among_the_top_quotations(papers):
    assert any("8 feedforward blocks" in s or "of the 8 experts" in s for s in top(papers, "mixtral", "How many experts are in each layer?"))


def test_other_counting_questions_keep_finding_their_sentence(papers):
    assert any("8 groups" in s for s in top(papers, "gqa", "How many groups does GQA use in the experiments?"))
    assert any("7B" in s for s in top(papers, "mistral-7b", "How many parameters does Mistral 7B have?"))


def test_a_question_the_paper_cannot_answer_still_abstains(papers):
    assert verified_passages(papers["mixtral"], "How many legs does a spider have?") == []
