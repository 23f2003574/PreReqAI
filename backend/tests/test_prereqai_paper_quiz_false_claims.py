"""The false statements of the paper quiz replace a whole term, never part of a hyphenated compound ("GPT" in "GPT-3", "attention" in "self-attention", "PPO" in "PPO-based"), and never put
the paper's own method into a sentence about another one. Sentences quoted from the 14 Dec 2026 audit probe of the CoT, GQA and DPO papers (real text; the expected behaviour is a rule, not a label)."""
from types import SimpleNamespace

import pytest

from backend.tutor import paper_quiz

pytestmark = pytest.mark.prereqai

SENTENCES = [
    ("Large Language Model", "GPT", "Prompting PaLM 540B with eight exemplars surpasses even finetuned GPT-3 and prior best results on the GSM8K benchmark of math word problems."),
    ("Attention", "attention", "We replace the encoder self-attention layers and the decoder cross-attention layers with grouped-query attention in every block of the model."),
    ("Proximal Policy Optimization", "PPO", "Existing methods, including PPO-based RLHF, fit a reward model and then optimise the language model against that learned reward with reinforcement learning."),
]


def _session(title, evidence, contributions=()):
    roles = {name: {"role": "contribution"} for name in contributions}
    return SimpleNamespace(paper=SimpleNamespace(metadata=SimpleNamespace(title=title)), report={"concept_roles": roles}), evidence


def _evidence(concept, term, sentence, index):
    return {"concept": concept, "passages": [{"passage_id": f"p{index}", "sentence": sentence, "matched_term": term, "page_number": 1, "section": "1 Introduction"}]}


@pytest.mark.parametrize("concept,term,sentence", SENTENCES)
def test_no_false_claim_replaces_part_of_a_hyphenated_compound(concept, term, sentence):
    filler = _evidence("Fine-Tuning", "fine-tuning", "Fine-tuning adapts a pretrained language model to a downstream task with a small labelled dataset and a low learning rate.", 0)
    others = [_evidence("Chain-of-Thought", "chain of thought", sentence, 2), _evidence("Grouped-Query Attention", "grouped-query attention", "x", 3)]
    session, evidence = _session("A study of something else", [filler, _evidence(concept, term, sentence, 1), *others])
    for claim in paper_quiz._claims(session, evidence):
        if claim["answer"] == "false" and claim["concept"] == concept:
            pytest.fail(f"made a false claim from a compound: {claim['prompt']}")


def test_a_whole_word_occurrence_is_still_replaced():
    filler = _evidence("Fine-Tuning", "fine-tuning", "Fine-tuning adapts a pretrained language model to a downstream task with a small labelled dataset and a low learning rate.", 0)
    target = _evidence("Attention", "attention", "Multi-head attention runs several attention functions in parallel and concatenates their outputs before a final projection.", 1)
    session, evidence = _session("A study", [filler, target, _evidence("Dropout", "dropout", "x", 2)])
    target["passages"][0]["sentence"] = "Each layer applies attention to the full input sequence and then a position-wise feed-forward network to every token."
    (false,) = [c for c in paper_quiz._claims(session, evidence) if c["answer"] == "false"]
    assert "applies fine-tuning to the full input" in false["prompt"]  # in the case of the replaced span: capitals would give the swap away


def test_the_papers_own_method_is_never_swapped_in():
    title = "Direct Preference Optimization: Your Language Model is Secretly a Reward Model"
    filler = _evidence("Fine-Tuning", "fine-tuning", "Fine-tuning adapts a pretrained language model to a downstream task with a small labelled dataset and a low learning rate.", 0)
    target = _evidence("Reward Model", "reward model", "The reward model is trained on human preference pairs and then used to score samples drawn from the policy during optimisation.", 1)
    session, evidence = _session(title, [_evidence("Direct Preference Optimization", "DPO", "x", 2), filler, target])
    false = [c for c in paper_quiz._claims(session, evidence) if c["answer"] == "false"]
    assert false and all("Direct Preference Optimization" not in c["prompt"] for c in false)


def test_a_concept_the_paper_contributes_is_never_swapped_in():
    filler = _evidence("Fine-Tuning", "fine-tuning", "Fine-tuning adapts a pretrained language model to a downstream task with a small labelled dataset and a low learning rate.", 0)
    target = _evidence("Cross-Attention", "cross-attention", "We apply MQA and GQA to decoder self-attention and cross-attention, but not encoder self-attention, in every model.", 1)
    session, evidence = _session("GQA: Training Generalized Multi-Query Transformer Models", [_evidence("Grouped-Query Attention", "GQA", "x", 2), filler, target], ["Grouped-Query Attention"])
    false = [c for c in paper_quiz._claims(session, evidence) if c["answer"] == "false"]
    assert false and all("Grouped-Query Attention" not in c["prompt"] for c in false)
