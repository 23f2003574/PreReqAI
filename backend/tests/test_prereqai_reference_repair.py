"""Reference titles and authors repaired from the paper's own words (18 Dec audit task 12): a hyphen the page left at a line end ("condi- tional", "Thomp- son") is joined, a real compound keeps its hyphen,
and a title the bibliography lower-cased ("Mistral 7b", "Gshard", "Palm", "Jax") gets the capitals the paper itself writes. Resolver keys (arXiv id, DOI, reference number) and raw text are not changed."""
import os

import pytest

from backend.parsing.reference_metadata_parser import ReferenceMetadataParser, restore_case, vocabulary, _join_wrapped
from backend.platform import platform
from backend.session import session_manager

BODY = "We use conditional computation. GShard and PaLM and JAX and Mistral 7B. Thompson wrote it. Language models are zero-shot learners. The Mirhoseini paper. PaLM PaLM JAX JAX GShard 7B 7B."
WORDS = vocabulary(BODY)


@pytest.mark.parametrize("wrapped, repaired", [("condi- tional computation", "conditional computation"), ("Thomp- son", "Thompson"), ("Mirho- seini", "Mirhoseini"), ("Lan- guage", "Language"),
                                               ("rein- forcement", "reinforcement"), ("manip- ulators", "manipulators"), ("phys- ical", "physical")])
def test_a_hyphen_left_at_a_line_end_is_joined(wrapped, repaired):
    assert _join_wrapped(wrapped, WORDS) == repaired and _join_wrapped(wrapped, None) == repaired


@pytest.mark.parametrize("compound", ["Hatfield- Dodds", "zero- shot", "state- of-the-art", "few- shot", "Ming- Wei", "multi- task"])
def test_a_real_compound_keeps_its_hyphen(compound):
    assert _join_wrapped(compound, WORDS) == compound.replace("- ", "-") and _join_wrapped(compound, None) == compound.replace("- ", "-")


def test_title_words_lowercased_by_the_bibliography_take_the_paper_s_spelling():
    assert restore_case("Mistral 7b", WORDS) == "Mistral 7B" and restore_case("Gshard: Scaling", WORDS) == "GShard: Scaling"
    assert restore_case("Palm: Scaling", WORDS) == "PaLM: Scaling" and restore_case("A library for Jax", WORDS) == "A library for JAX"
    assert restore_case("Attention is all you need", WORDS) == "Attention is all you need" and restore_case("Mistral 7b", None) == "Mistral 7b"


def test_a_word_the_paper_never_capitalises_otherwise_is_left_alone():
    assert restore_case("The Computation of Language", vocabulary("the computation of language, computation of Language")) == "The Computation of Language"


def test_the_parser_repairs_authors_and_titles_but_not_the_identifiers():
    raw = "[3] Dmitry Lepikhin, Dan Thomp- son, and Orhan Mirho- seini. Gshard: Scaling giant models with condi- tional computation. arXiv preprint arXiv:2006.16668, 2020. doi:10.1234/ab- cd"
    meta = ReferenceMetadataParser().parse(raw, WORDS)
    assert meta["title"] == "GShard: Scaling giant models with conditional computation" and "Dan Thompson" in meta["authors"] and "Orhan Mirhoseini" in meta["authors"]
    assert meta["arxiv_id"] == "2006.16668" and meta["doi"] is not None and ReferenceMetadataParser().parse(raw)["title"].startswith("Gshard")


@pytest.fixture(scope="module")
def papers(tmp_path_factory):
    patch = pytest.MonkeyPatch()
    patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))  # restored below: a module fixture must not leave the folder set for other test files
    root = os.path.join(os.path.dirname(__file__), "..", "prereqai_eval")
    found = {name: session_manager.get(platform.analyze(os.path.join(root, path))["session_id"]).paper
             for name, path in (("mixtral", "benchmark/pdfs/mixtral.pdf"), ("gqa", "heldout/pdfs/gqa.pdf"))}
    patch.undo()
    return found


def test_real_bibliographies_lose_their_wrap_hyphens_and_regain_their_capitals(papers):
    titles = {(n, r.reference_number): r.title for n, p in papers.items() for r in p.related_papers}
    assert titles[("mixtral", 21)].startswith("GShard") and "conditional" in titles[("mixtral", 21)] and titles[("mixtral", 24)].startswith("BBQ")
    assert titles[("gqa", 3)].startswith("PaLM") and "modeling" in titles[("gqa", 3)] and "transformer" in titles[("gqa", 23)] and "platform" in titles[("gqa", 26)]  # 23 Dec 2026: Rabe 2023 and one more single-author entry no longer merged into a neighbour
    assert any(r.title.startswith("JAX") for r in papers["gqa"].related_papers)
    people = {a for p in papers.values() for r in p.related_papers for a in r.authors}
    assert "Azalia Mirhoseini" in people


def test_the_raw_reference_text_and_resolver_keys_are_unchanged(papers):
    paper = papers["mixtral"]
    assert any(r.raw_text != " ".join(t.title.split()) for r, t in zip(paper.references, paper.related_papers, strict=True))
    assert all(r.reference_number == p.reference_number for r, p in zip(paper.references, paper.related_papers, strict=True))
