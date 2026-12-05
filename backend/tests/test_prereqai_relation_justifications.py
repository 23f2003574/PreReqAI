"""A quoted sentence must show the dependency or say it only mentions the prerequisite; a sentence about a dependent concept, or about a method's own name, is no evidence."""
from pathlib import Path

import pytest

from backend.prerequisites.prerequisite_justification_engine import PrerequisiteJustificationEngine as Engine

pytestmark = pytest.mark.prereqai
S = lambda text, n=1, section="Method": ("p", 0, 0, section, text, n)  # noqa: E731  (a quotable sentence tuple as backend.evidence yields them)


def graded(sentences, name, dependents=()):
    return Engine._graded(sorted(sentences, key=lambda i: i[:3]), name, list(dependents), Engine._own_names(sentences))


def test_a_cue_sentence_is_a_relation_and_a_bare_mention_is_a_mention():
    out = graded([S("The policy gradient builds on probability theory and expectations."), S("We report probability of success in Table 2.")], "Probability")
    assert [q["relation"] for q in out] == ["relation", "mention"]


def test_a_sentence_with_a_concept_that_needs_it_is_a_relation():
    out = graded([S("A reward model assigns a probability to each response.")], "Probability", ["Reward Model"])
    assert out[0]["relation"] == "relation"


def test_a_sentence_about_only_a_dependent_is_never_evidence():
    assert graded([S("The GPT-4 (C) prompt also asks which summary is more concise.")], "Neural Networks", ["Large Language Model"]) == []


def test_the_methods_own_name_is_not_a_mention_of_a_subject_inside_it():
    own = [S("We introduce Direct Preference Optimization (DPO), a simple algorithm."), S("DPO requires no sampling.")]
    assert graded(own, "Optimization") == []
    assert graded([*own, S("The optimization objective is convex and relies on Optimization theory.")], "Optimization")[0]["relation"] == "relation"


def test_quotes_are_exact_sentences_with_their_page():
    out = graded([S("The posterior builds on probability.", 2), S("Accuracy and probability are plotted.", 3)], "Probability")
    assert out[0]["sentence"] == "The posterior builds on probability." and out[0]["page_number"] == 2 and Engine.NOT_DISCUSSED.startswith("Implied")


def test_dpo_real_paper_has_no_unrelated_justifications():
    from backend.platform.prereqai_platform import PreReqAIPlatform

    pdf = Path(__file__).resolve().parents[1] / "prereqai_eval" / "benchmark" / "pdfs" / "dpo.pdf"
    items = {j["concept"]: j for j in PreReqAIPlatform().analyze(str(pdf))["report"]["prerequisite_justifications"]}
    for concept in ("Neural Networks", "Calculus", "Information Theory"):
        if concept in items:
            assert items[concept]["evidence_grade"] == "none" and items[concept]["basis"] == "registry_rule"
    for item in items.values():
        grade = item["evidence_grade"]
        assert grade in ("relation", "mention", "none")
        assert grade != "relation" or " is needed here. The paper says: " in item["justification"]
        assert grade != "none" or not item["evidence"]
        assert (grade == "mention") == item["justification"].startswith("The paper mentions ")
        if grade == "relation":
            assert item["evidence"][0]["relation"] == "relation"
