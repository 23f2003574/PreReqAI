"""Notebook cell labels are not citations (reported 26 Dec 2026): a notebook printed to PDF has "In [26]:" and "Out[3]:" prompts, and the 26 became reference [26]. A citation that
follows the word "in" in prose, or starts a sentence ("In [26], Smith showed"), still counts."""
import pytest

from backend.parsing.citation_extractor import CITATION_PATTERN

pytestmark = pytest.mark.prereqai


@pytest.mark.parametrize("text", ["In [26]: model.fit(X, y)", "Out[3]: 0.9705", "Out [4]: 7"])
def test_a_cell_prompt_is_not_a_citation(text):
    assert not CITATION_PATTERN.search(text)


@pytest.mark.parametrize("text, found", [("as shown in [26] and [1, 2]", ["26", "1, 2"]), ("In [26], Smith showed it", ["26"]), ("see in [3]: details", ["3"])])
def test_a_citation_in_prose_still_counts(text, found):
    assert [m.group(1) for m in CITATION_PATTERN.finditer(text)] == found
