"""Evidence-gated mathematical prerequisites.

The prerequisite rules say which mathematics an idea builds on (a Large Language Model needs Linear Algebra and Probability, Fine-Tuning needs Calculus). Applied to every paper that mentions such an
idea they hand the same three subjects to a prompting paper that contains no mathematics at all. For a FULL paper, a mathematical subject is therefore kept only when the paper shows it uses it:
* USE_MIN or more uses, counting the paper's own technical mentions of the subject (`direct_subject_mentions`) plus the equations whose text needs it (`parsing.math_subtopics`); or
* for Linear Algebra, a matrix-computation concept (an attention variant, a feed-forward block: ARCHITECTURE_CONTRIBUTIONS) that is the paper's contribution or is mentioned ARCHITECTURE_MENTIONS or more times; or
* the paper states it (that happens later, in parsing.stated_prerequisites.apply, and re-adds the subject with its quotation).
Short texts (notes, abstracts) are not gated: with so little text there is no evidence of absence. A dropped subject is listed in `paper.gated_prerequisites` with the reason, never silently."""
MATH_SUBJECTS = frozenset({"Linear Algebra", "Probability", "Calculus", "Statistics", "Optimization", "Information Theory"})
USE_MIN = 3
ARCHITECTURE_CONTRIBUTIONS = frozenset({"Attention", "Self-Attention", "Multi-Head Attention", "Grouped-Query Attention", "Transformer", "Mixture of Experts", "Sparse Attention", "Sliding Window Attention",
                                        "Graph Attention Network", "Convolutional Neural Network", "Feed Forward Network"})
ARCHITECTURE_MENTIONS = 4  # a matrix-computation concept the paper is built around: its contribution, or at least this many mentions


def use_evidence(paper, subject):
    """(mentions, equations): the paper's own technical mentions of `subject` and the number of its equations whose text needs it."""
    from backend.parsing.math_subtopics import subtopics_of
    from backend.prerequisites.prerequisite_detector import direct_subject_mentions

    equations = sum(1 for e in getattr(paper, "equations", []) or [] if any(s == subject for _, s, _, _ in subtopics_of(e.expression)))
    return direct_subject_mentions(paper, subject) or 0, equations


def gate(paper, needed_by, role_map, full_paper):
    """Remove from `needed_by` ({prerequisite: [dependent concepts]}) the mathematical subjects the paper does not use; returns [{concept, reason}] of what was dropped."""
    if not full_paper:
        return []
    dropped = []
    for subject in [s for s in needed_by if s in MATH_SUBJECTS]:
        mentions, equations = use_evidence(paper, subject)
        if mentions + equations >= USE_MIN:
            continue
        if subject == "Linear Algebra" and any(role_map.get(name, {}).get("role") == "contribution" or role_map.get(name, {}).get("mentions", 0) >= ARCHITECTURE_MENTIONS for name in needed_by[subject] if name in ARCHITECTURE_CONTRIBUTIONS):
            continue
        dropped.append({"concept": subject, "reason": f"the paper shows no use of {subject} ({mentions} technical mention(s), {equations} equation(s) needing it; at least {USE_MIN} uses are needed): "
                                                     f"implied only by {', '.join(needed_by[subject])}"})
        del needed_by[subject]
    return dropped
