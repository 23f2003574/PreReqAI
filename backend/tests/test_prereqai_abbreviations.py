"""One shared parser of a paper's own abbreviation definitions: the twelve audit probes, the other written forms, false definitions, and isolation between papers."""
from types import SimpleNamespace as N

import pytest

from backend import abbreviations, retrieval
from backend.concepts import candidate_terms as ct

pytestmark = pytest.mark.prereqai

PROBES = {
    "We use Reinforcement Learning from Human Feedback (RLHF) to align models.": ("rlhf", "Reinforcement Learning from Human Feedback"),
    "Direct Preference Optimization (DPO) avoids a reward model.": ("dpo", "Direct Preference Optimization"),
    "Mixture of Experts (MoE) layers are sparse.": ("moe", "Mixture of Experts"),
    "Grouped-Query Attention (GQA) shares keys.": ("gqa", "Grouped-Query Attention"),
    "Reinforcement Learning from AI Feedback (RLAIF) is used.": ("rlaif", "Reinforcement Learning from AI Feedback"),
    "Large Language Models (LLMs) are strong.": ("llm", "Large Language Models"),
    "Proximal Policy Optimization (PPO) is standard.": ("ppo", "Proximal Policy Optimization"),
    "Supervised Fine-Tuning (SFT) precedes it.": ("sft", "Supervised Fine-Tuning"),
    "Kullback-Leibler (KL) divergence is a measure.": ("kl", "Kullback-Leibler"),
    "Rotary Position Embedding (RoPE) is used.": ("rope", "Rotary Position Embedding"),
    "Low-Rank Adaptation (LoRA) is cheap.": ("lora", "Low-Rank Adaptation"),
    "Sliding Window Attention (SWA) limits context.": ("swa", "Sliding Window Attention"),
}


@pytest.mark.parametrize("sentence,expected", PROBES.items())
def test_every_audit_probe_is_resolved(sentence, expected):
    found = abbreviations.find_definitions([sentence])
    assert found[expected[0]]["phrase"] == expected[1]


def test_the_other_written_forms():
    assert abbreviations.find_definitions(["RLHF (Reinforcement Learning from Human Feedback) is common."])["rlhf"]["form"] == "reverse"
    assert abbreviations.find_definitions(["Chain of Thought, also known as CoT, helps."])["cot"]["phrase"] == "Chain of Thought"
    assert abbreviations.find_definitions(["Chain of Thought (also known as CoT) helps."])["cot"]["form"] == "also_known_as"
    assert abbreviations.find_definitions(["We train Large Language Models (LLMs) and Low-Rank Adaptation (LoRA)."]).keys() >= {"llm", "lora"}


@pytest.mark.parametrize("sentence", ["The results (RL) improved.", "We then evaluate the model (MoE) quickly.", "Some other things (ABC) were seen.", "See Figure 2 (b) for details.", "Reinforcement Learning (R) works."])
def test_false_definitions_are_rejected(sentence):
    assert abbreviations.find_definitions([sentence]) == {}


def test_definitions_never_leak_between_papers():
    a = retrieval._local_terms(["Proximal Policy Optimization (PPO) is standard."])
    b = retrieval._local_terms(["Preference Pair Optimization (PPO) is ours."])
    assert a["ppo"] != b["ppo"] and retrieval._local_terms(["Nothing is defined here."]) == {}
    assert abbreviations.find_definitions(["Proximal Policy Optimization (PPO) is standard."]).keys() == {"ppo"} and abbreviations.find_definitions([]) == {}


def test_a_question_with_the_plural_abbreviation_is_expanded():
    local = retrieval._local_terms(["Large Language Models (LLMs) are strong."])
    assert retrieval._local_expansion("How do LLMs reason?", set(), local)


def test_the_candidate_finder_uses_the_same_alignment():
    assert ct._aligned(["preferences", "using", "reinforcement", "learning"], "RL") == ["reinforcement", "learning"]
    assert ct._aligned(["unrelated", "words"], "XYZ") == ["unrelated", "words"]
