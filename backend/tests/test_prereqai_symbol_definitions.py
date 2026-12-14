"""Symbol definitions read from the sentences of real papers (DPO, Mixtral). The expected entries were written by an AI assistant on 14 Dec 2026: development data, provisional, not
human-reviewed and not a held-out evaluation. The measured precision and recall are printed, not gated."""
import pytest

from backend.parsing.equation_links import definitions

pytestmark = pytest.mark.prereqai

CASES = [
    ("These are then presented to human labelers who express preferences for one answer, denoted as yw ≻yl | x where yw and yl denotes the preferred and dispreferred completion amongst "
     "(y1, y2) respectively.", {"yw": "the preferred completion amongst (y1, y2)", "yl": "the dispreferred completion amongst (y1, y2)"}),
    ("where σ is the logistic function.", {"σ": "the logistic function"}),
    ("We say that two reward functions r(x, y) and r′(x, y) are from the same equivalence class if r′(x, y) = r(x, y) + f(x) for some function f.", {}),
    ("Here, G(x)i denotes the n-dimensional output of the gating network for the i-th expert, and Ei(x) is the output of the i-th expert network.",
     {"G(x)i": "the n-dimensional output of the gating network for the i-th expert", "Ei(x)": "the output of the i-th expert network"}),
    ("where β is a parameter controlling the deviation from the base reference policy πref, namely the ini- tial SFT model πSFT.",
     {"β": "a parameter controlling the deviation from the base reference policy πref, namely the ini- tial SFT model πSFT"}),
    ("Let W denotes the weight matrix of the attention layer.", {"W": "the weight matrix of the attention layer"}),
]


@pytest.mark.parametrize("sentence,expected", CASES)
def test_each_sentence_yields_exactly_its_definitions(sentence, expected):
    assert dict(definitions(sentence)) == expected


def test_precision_and_recall_on_the_development_cases_are_reported():
    found = {(sentence, s, m) for sentence, _ in CASES for s, m in definitions(sentence)}
    gold = {(sentence, s, m) for sentence, expected in CASES for s, m in expected.items()}
    precision, recall = len(found & gold) / max(1, len(found)), len(found & gold) / max(1, len(gold))
    print(f"symbol definitions (AI-written development cases): precision {precision:.2f}, recall {recall:.2f}, n={len(gold)}")
    assert precision == 1.0 and recall == 1.0
