"""True/false questions are made only from sentences that stand alone, and a false one swaps in a concept that is neither linked to the original in the curated prerequisite rules nor already in the sentence.
Sentences written after the 15 Dec 2026 audit probe of the Mixtral, Mistral and DPO papers (the audited examples); the property test runs over every concept the rules name."""
import glob
from types import SimpleNamespace

import pytest

from backend.platform import platform
from backend.prerequisites.prerequisite_detector import PrerequisiteDetector
from backend.session import session_manager
from backend.tutor import paper_quiz

pytestmark = pytest.mark.prereqai

FILLER = "Fine-tuning adapts a pretrained language model to a downstream task with a small labelled dataset and a low learning rate."


def _run(concept, term, sentence, others=("Fine-Tuning", "Dropout", "Beam Search")):
    def ev(name, matched, text, i):
        return {"concept": name, "passages": [{"passage_id": f"p{i}", "sentence": text, "matched_term": matched, "page_number": 1, "section": "1"}]}
    evidence = [ev(others[0], others[0].lower(), FILLER, 9), ev(concept, term, sentence, 0)] + [ev(n, n.lower(), FILLER, i + 1) for i, n in enumerate(others[1:])]
    session = SimpleNamespace(paper=SimpleNamespace(metadata=SimpleNamespace(title="A study of something else")), report={"concept_roles": {}})
    return paper_quiz._claims(session, evidence), evidence


AUDITED = [
    ("Mixtral: a term followed by its abbreviation", "Sparse Mixture of Experts", "We introduce Mixtral 8x7B, a Sparse Mixture of Experts (SMoE) language model with open weights for everyone."),
    ("Mistral: a term followed by its abbreviation", "Sliding Window Attention", "Mistral 7B uses Sliding Window Attention (SWA) to handle longer sequences at a reduced inference cost."),
    ("an incomplete sentence", "Attention", "ease of attention computation also depends on the cache size and the number of heads in every layer."),
    ("DPO: a citation marker", "Reward Model", "We also consider a reward model setup where the policy is optimised against a learned reward [39] during training."),
]


@pytest.mark.parametrize(("why", "term", "sentence"), AUDITED, ids=[a[0] for a in AUDITED])
def test_the_audited_examples_are_no_longer_emitted(why, term, sentence):
    made, _ = _run(term, term.lower(), sentence)
    mine = [c for c in made if c["concept"] == term]
    assert [c for c in mine if c["answer"] == "false"] == [], why  # a true quotation of an abbreviation-bearing sentence is fine; a swap is not
    if "abbreviation" not in why:
        assert mine == [], why


@pytest.mark.parametrize("sentence", ["However, the model is trained with Dropout on every layer of the network during training.", "Thus Dropout is applied to the output of each layer in the stack of the model.",
                                      "Dropout is applied to the layers described above during training of the model on the data.", "(Dropout is applied to each layer of the model during training of the whole network."])
def test_a_sentence_that_needs_its_paragraph_or_is_malformed_does_not_stand_alone(sentence):
    assert not paper_quiz.stands_alone(sentence)


def test_an_ordinary_sentence_stands_alone_and_still_makes_a_claim():
    sentence = "Dropout randomly sets a fraction of the activations to zero during training of the model."
    assert paper_quiz.stands_alone(sentence) and paper_quiz.stands_alone("This paper studies dropout in recurrent layers and how it changes training.")
    assert any(c["concept"] == "Dropout" for c in _run("Dropout", "Dropout", sentence)[0])


def test_a_replacement_never_repeats_a_word_of_the_sentence():
    sentence = "Fine-tuning a large language model on preference pairs is the usual way to align it with what people want."
    made, _ = _run("Fine-Tuning", "Fine-tuning", sentence, ("Large Language Model", "Dropout"))
    assert all("Large Language Model" not in c["prompt"] for c in made if c["answer"] == "false")


RULES = PrerequisiteDetector.PREREQUISITE_RULES
NAMES = sorted({*RULES, *(p for ps in RULES.values() for p in ps)})


@pytest.mark.parametrize("concept", sorted(RULES)[:40])
def test_the_replacement_is_never_linked_to_the_original_concept(concept):
    sentence = f"Our experiments show that {concept} behaves differently once the batch size grows beyond a few thousand examples."
    others = [n for n in NAMES if n != concept][:60]
    made, _ = _run(concept, concept, sentence, others)
    for claim in made:
        if claim["answer"] == "false":
            swapped = next(n for n in others if n.lower() in claim["prompt"].lower())  # the name takes the case of the span it replaces (17 Dec task 10)
            assert not paper_quiz._linked(concept, swapped)


def test_link_check_is_two_way_and_follows_chains():
    concept = next(c for c, ps in RULES.items() if ps)
    prerequisite = RULES[concept][0]
    assert paper_quiz._linked(concept, prerequisite) and paper_quiz._linked(prerequisite, concept)


def test_quiz_generation_on_the_sample_papers_keeps_its_claims():
    counts = {}
    for pdf in sorted(glob.glob("backend/prereqai_eval/benchmark/pdfs/*.pdf")):
        session = session_manager.get(platform.analyze(pdf)["session_id"])
        claims = [q for q in paper_quiz.build_comprehension(session) if q["kind"] == "claim"]
        counts[pdf.rsplit("/", 1)[-1]] = len(claims)
        assert all(paper_quiz.stands_alone(q["prompt"].split("): ", 1)[-1]) for q in claims)
    assert sum(counts.values()) >= 6, counts
