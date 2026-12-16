"""Author extraction against the bundled manifests (16 Dec audit task 11): multi-word name particles ("Diego de las Casas") and comma-separated author lines no longer end the author
block after its first line, while title and affiliation lines are still never taken as authors."""
import json
import re
import unicodedata

import pymupdf
import pytest

from backend.ingestion.document_metadata_extractor import DocumentMetadataExtractor as Extractor

pytestmark = pytest.mark.prereqai
MANIFESTS = {"heldout": "backend/prereqai_eval/heldout", "benchmark": "backend/prereqai_eval/benchmark"}
COMPLETE = ("gqa", "mistral-7b", "dpo", "mixtral", "chain-of-thought")  # the manifest lists every author (Constitutional AI lists the first five of about fifty)


def _norm(name):
    """A name compared without case, accents' composition or middle initials ("Ed H. Chi" is "ed chi")."""
    return " ".join(w for w in unicodedata.normalize("NFKC", name).lower().replace(".", ". ").split() if not re.fullmatch(r"[a-z]\.", w))


def _papers():
    for folder in MANIFESTS.values():
        for paper in json.load(open(f"{folder}/manifest.json", encoding="utf-8"))["papers"]:
            if paper["id"] in COMPLETE or paper["id"] == "constitutional-ai":
                yield paper["id"], f"{folder}/pdfs/{paper['id']}.pdf", paper["authors"]


@pytest.mark.parametrize("paper,path,truth", list(_papers()))
def test_author_recall_is_at_least_095_and_no_title_line_is_an_author(paper, path, truth):
    with pymupdf.open(path) as pdf:
        found = [a.strip() for a in Extractor._author_from_first_page(pdf).split(",") if a.strip()]
        title = " ".join(Extractor._title_from_first_page(pdf).split()).lower()
    got = {_norm(a) for a in found}
    recall = sum(_norm(a) in got for a in truth) / len(truth)
    assert recall >= (0.95 if paper in COMPLETE else 1.0), (paper, [a for a in truth if _norm(a) not in got])
    assert not any(a.lower() in title for a in found), (paper, found)


def test_a_multi_word_particle_is_part_of_a_name():
    assert Extractor._is_name("Diego de las Casas") and Extractor._is_name("Jan van der Berg") and not Extractor._is_name("de las Casas")


class _Page:
    def __init__(self, lines):
        self.lines = lines

    def get_text(self, kind="text"):
        if kind == "dict":
            return {"blocks": [{"lines": [{"spans": [{"text": line, "size": 18 if i == 0 else 10}]}]} for i, line in enumerate(self.lines)]}
        return "\n".join(self.lines)


def _authors(*lines):
    return Extractor._author_from_first_page([_Page(list(lines))])


def test_one_odd_item_does_not_end_the_author_block_and_affiliations_are_not_authors():
    assert _authors("A Study of Things", "Ada Lovelace, Alan Turing, Jo,", "Grace Hopper, Edsger Dijkstra", "Abstract") == "Ada Lovelace, Alan Turing, Grace Hopper, Edsger Dijkstra"
    assert _authors("A Study of Things", "Ada Lovelace", "Department of Computer Science, Stanford University", "Alan Turing", "Abstract") == "Ada Lovelace, Alan Turing"
    assert _authors("A Study of Things", "Google Research, Brain Team", "Abstract") == ""


def test_the_wrapped_title_line_of_gqa_is_not_its_first_author():
    with pymupdf.open("backend/prereqai_eval/heldout/pdfs/gqa.pdf") as pdf:
        first = Extractor._author_from_first_page(pdf).split(",")[0].strip()
    assert first == "Joshua Ainslie"
