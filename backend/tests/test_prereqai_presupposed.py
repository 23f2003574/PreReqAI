"""Presupposed prerequisites: what a paper builds on without the table, or the repeated-use rule, recommending it. The real-paper labels are AI-written and PROVISIONAL; the held-out papers are scored apart from the papers the rules were developed on."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.prerequisites import concept_roles

pytestmark = pytest.mark.prereqai
GRAPH = Path(concept_roles.__file__).with_name("prerequisite_graph.json")


def paper_with(monkeypatch, sentences):
    """A stand-in paper whose quotable sentences are `sentences` = [(section, sentence, page)]."""
    monkeypatch.setattr(concept_roles, "quotable_sentences", lambda _paper: [(0, 0, 0, section, sentence, page) for section, sentence, page in sentences])
    return SimpleNamespace(paragraphs=[object()])


def role(kind="background", mentions=4):
    return {"role": kind, "mentions": mentions, "sections": 2, "evidence": []}


def test_a_sentence_saying_the_paper_is_based_on_a_concept_presupposes_it_and_is_quoted_exactly(monkeypatch):
    sentence = "Our model is based on a transformer architecture and uses the same tokenizer."
    paper = paper_with(monkeypatch, [("2 Architecture", sentence, 3)])
    found = concept_roles.presupposed(paper, {"Transformer": role()})
    assert [f["name"] for f in found] == ["Transformer"] and found[0]["via"] == "cue"
    assert found[0]["evidence"]["sentence"] == sentence and found[0]["evidence"]["page_number"] == 3 and found[0]["evidence"]["section"] == "2 Architecture"


@pytest.mark.parametrize("sentence", ["The experts follow the Transformer feed-forward design.", "We adopt a vanilla Transformer decoder.", "Our encoder builds on the Transformer.", "It has the same architecture as the Transformer."])
def test_each_cue_wording_is_recognised(monkeypatch, sentence):
    assert [f["name"] for f in concept_roles.presupposed(paper_with(monkeypatch, [("3 Method", sentence, 2)]), {"Transformer": role()})] == ["Transformer"]


@pytest.mark.parametrize("sentence", ["The Transformer is mentioned here only once.", "Results are as follows for the Transformer.", "Based on these findings, we study the Transformer.", "We follow the protocol of the authors, and the Transformer is unrelated to this."])
def test_a_sentence_without_the_cue_next_to_the_concept_does_not_presuppose_it(monkeypatch, sentence):
    assert concept_roles.presupposed(paper_with(monkeypatch, [("3 Method", sentence, 2)]), {"Transformer": role()}) == []


def test_a_cue_in_related_work_is_not_evidence_that_the_paper_builds_on_the_concept(monkeypatch):
    paper = paper_with(monkeypatch, [("2 Related Work", "Earlier systems are based on the Transformer.", 2)])
    assert concept_roles.presupposed(paper, {"Transformer": role()}) == []


def test_the_papers_own_contribution_is_never_presupposed(monkeypatch):
    paper = paper_with(monkeypatch, [("1 Introduction", "Our method is based on Mixture of Experts layers.", 1)])
    assert concept_roles.presupposed(paper, {"Mixture of Experts": role("contribution")}) == []


def test_a_term_that_is_merely_frequent_is_not_presupposed(monkeypatch):
    paper = paper_with(monkeypatch, [("3 Method", "The Transformer is used. The Transformer is large. The Transformer trains.", 2)] * 6)
    assert concept_roles.presupposed(paper, {"Transformer": role(mentions=40)}) == []


def test_a_graph_edge_presupposes_a_concept_the_paper_mentions_and_the_path_is_the_evidence(monkeypatch):
    paper = paper_with(monkeypatch, [])
    found = concept_roles.presupposed(paper, {"Large Language Model": role(mentions=15), "Transformer": role(mentions=3)})
    assert [(f["name"], f["via"]) for f in found] == [("Transformer", "graph")]
    assert found[0]["evidence"]["path"] == ["Large Language Model", "Transformer"] and found[0]["evidence"]["rationale"]


def test_a_graph_edge_needs_the_concept_to_appear_in_the_paper_and_the_user_not_to_be_incidental(monkeypatch):
    paper = paper_with(monkeypatch, [])
    assert concept_roles.presupposed(paper, {"Large Language Model": role()}) == []  # the paper never mentions the Transformer: the edge alone recommends nothing
    assert concept_roles.presupposed(paper, {"Large Language Model": role("incidental", 1), "Transformer": role()}) == []


def test_one_passing_mention_is_not_enough_for_a_graph_path(monkeypatch):
    paper = paper_with(monkeypatch, [])
    one = {**role(mentions=1), "sections": 1}
    assert concept_roles.presupposed(paper, {"Large Language Model": role(), "Transformer": one}) == []  # the DPO paper mentions the Transformer once
    assert concept_roles.presupposed(paper, {"Large Language Model": role(), "Transformer": {**role(mentions=5), "sections": 1}}) == []


def test_a_graph_edge_never_presupposes_the_papers_own_contribution_and_does_not_chain(monkeypatch):
    paper = paper_with(monkeypatch, [])
    assert concept_roles.presupposed(paper, {"Large Language Model": role(), "Transformer": role("contribution")}) == []
    two = concept_roles.presupposed(paper, {"Grouped-Query Attention": role(), "Multi-Head Attention": role(), "Transformer": role()})
    assert [f["name"] for f in two] == ["Multi-Head Attention"]  # Grouped-Query Attention -> Multi-Head Attention; no hop on to the Transformer


def test_listed_prerequisites_are_not_repeated(monkeypatch):
    paper = paper_with(monkeypatch, [("3 Method", "We adopt a vanilla Transformer decoder.", 2)])
    assert concept_roles.presupposed(paper, {"Transformer": role()}, listed={"Transformer"}) == []


def test_the_presupposed_edges_name_registry_concepts_have_a_rationale_and_make_no_cycle():
    from backend.concepts.concept_registry import ConceptRegistry

    names = {c.name for c in ConceptRegistry().all()}
    edges = json.loads(GRAPH.read_text(encoding="utf-8"))["presupposed_edges"]
    assert edges and all(e["concept"] in names and set(e["presupposes"]) <= names and e["rationale"] for e in edges)
    pairs = {(e["concept"], n) for e in edges for n in e["presupposes"]}
    assert not any((b, a) in pairs for a, b in pairs) and not any(a == b for a, b in pairs)


@pytest.fixture(scope="module")
def six():
    from backend.prereqai_eval import gate, prerequisite_eval

    data = prerequisite_eval.load()
    papers = gate._real_papers(set(data["papers"]))
    return papers, prerequisite_eval.evaluate(papers, data)


def test_every_presupposed_recommendation_of_a_real_paper_carries_a_quotation_or_a_graph_path(six):
    papers, _ = six
    found = [p for paper in papers.values() for p in paper.prerequisites if p.provenance.startswith("presupposed_")]
    assert found, "no real paper has a presupposed recommendation"
    for p in found:
        proof = p.evidence[0]
        if p.provenance == "presupposed_cue":
            assert proof["sentence"] and proof["page_number"], p.concept
        else:
            assert len(proof["path"]) == 2 and proof["rationale"], p.concept


def test_existing_prerequisites_survive_and_the_cue_recommendations_are_quotations_of_the_paper(six):
    papers, _ = six
    for paper in papers.values():
        text = " ".join(" ".join((q.content or "").split()) for q in paper.paragraphs)
        for p in paper.prerequisites:
            if p.provenance == "presupposed_cue":
                assert " ".join(p.evidence[0]["sentence"].split()) in text


def test_held_out_recall_rises_and_held_out_precision_does_not_fall_by_more_than_three_points(six):
    """Measured before the change (audit of 2026-12-02): held-out recall 0.789, precision 0.750 (15 tp, 5 fp, 4 fn); development recall 0.889, precision 0.640. Labels are AI-written, provisional and not human-reviewed."""
    from backend.prereqai_eval import prerequisite_eval

    split = prerequisite_eval.by_split(six[1])
    assert split["held_out"]["papers"] == 3 and split["development"]["papers"] == 3
    assert split["held_out"]["recall"] > 0.789 and split["held_out"]["precision"] >= 0.750 - 0.03
    assert split["development"]["recall"] >= 0.889 and split["development"]["precision"] >= 0.640 - 0.03


def test_the_two_groups_of_papers_are_disjoint_and_cover_the_six_annotated_papers():
    from backend.prereqai_eval import prerequisite_eval as pe

    assert not set(pe.DEVELOPMENT) & set(pe.HELD_OUT) and set(pe.DEVELOPMENT) | set(pe.HELD_OUT) == set(pe.load()["papers"])


def test_a_concept_the_paper_defines_itself_is_taught_not_presupposed(monkeypatch):
    paper = paper_with(monkeypatch, [("2 Background", "Self-attention is a mechanism that relates positions of one sequence.", 2), ("3 Method", "Our encoder builds on self-attention layers.", 3)])
    assert concept_roles.presupposed(paper, {"Self-Attention": role()}) == []


def test_a_concept_the_paper_works_through_in_its_method_section_is_covered_not_presupposed(monkeypatch):
    sentences = [("1 Introduction", "Our model is based on self-attention.", 1)] + [("3 Method", f"Self-attention step {i} mixes the positions.", 3) for i in range(3)]
    assert concept_roles.presupposed(paper_with(monkeypatch, sentences), {"Self-Attention": role()}) == []
    assert [f["name"] for f in concept_roles.presupposed(paper_with(monkeypatch, sentences[:2]), {"Self-Attention": role()})] == ["Self-Attention"]  # mentioned once in a Method sentence: still a cue


def test_a_sentence_describing_what_the_paper_itself_studies_is_not_a_cue(monkeypatch):
    paper = paper_with(monkeypatch, [("1 Introduction", "We study a Transformer model built on self-attention for sequence tasks.", 1)])
    assert concept_roles.presupposed(paper, {"Self-Attention": role(), "Transformer": role("contribution")}) == []
    assert [f["name"] for f in concept_roles.presupposed(paper_with(monkeypatch, [("1 Introduction", "Mistral 7B is based on a transformer architecture.", 1)]), {"Transformer": role()})] == ["Transformer"]
