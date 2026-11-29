import json

import pytest

from backend.parsing import stated_prerequisites as sp
from backend.prereqai_eval import gate

pytestmark = pytest.mark.prereqai
FIXTURES = json.loads((__import__("pathlib").Path(__file__).resolve().parents[1] / "prereqai_eval" / "fixtures" / "stated_prerequisites.json").read_text(encoding="utf-8"))


def test_at_least_thirty_new_negative_cases_are_all_rejected():
    cases = FIXTURES["reader_negative_cases"]
    assert len(cases) >= 30 and all(case["expected"] == [] for case in cases)
    result = sp.evaluate(cases)
    assert result["fp"] == 0 and result["precision"] == 1.0, [c["sentence"] for c in cases if sp.evaluate([c])["fp"]]


def test_positive_recall_is_unchanged():
    assert sp.evaluate(FIXTURES["cases"])["recall"] == 1.0


@pytest.mark.parametrize("sentence", ["Models without a background in statistics can use it.", "It works for authors without an understanding of calculus.",
                                      "Teams lacking a background in probability can still follow it."])
def test_without_a_and_an_negate_the_cue(sentence):
    assert sp.find_in_sentence(sentence)["cue"] is None


def test_reader_directed_sentences_still_count():
    for sentence in ("We assume the reader is familiar with linear algebra.", "Readers should be familiar with probability theory.",
                     "The authors assume familiarity with calculus."):
        assert sp.find_in_sentence(sentence)["cue"] == "explicit", sentence


def test_chain_of_thought_paper_has_no_false_stated_prerequisites():
    paper = gate._real_papers(["chain-of-thought"])["chain-of-thought"]
    found, _ = sp.extract(paper)
    assert [f["sentence"] for f in found if f["cue"] == "explicit"] == []
