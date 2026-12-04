import re

from backend.models import (
    Paper,
    PrerequisiteJustification,
)


class PrerequisiteJustificationEngine:
    """
    Explains why each prerequisite concept
    is required for understanding the paper.
    """

    JUSTIFICATIONS = {

        "Linear Algebra":
            "Matrix operations and vector representations are fundamental to many modern machine learning models.",

        "Probability":
            "Probability is required to understand prediction confidence, likelihoods, and normalization functions such as Softmax.",

        "Calculus":
            "Gradients and derivatives underlie gradient-based training of the models involved.",

        "Information Theory":
            "Entropy and KL divergence measure how far one distribution is from another and appear in many training objectives.",

        "Optimization":
            "Training methods such as gradient descent and Adam are optimisation algorithms, so their convergence and step-size behaviour are assumed.",

        "Statistics":
            "Likelihood estimation, overfitting and Monte Carlo sampling are statistical ideas about learning from finite data.",

        "Stochastic Processes":
            "Diffusion models describe noise added and removed over many steps, which is a stochastic process.",

        "Graphs":
            "Graph neural networks operate on nodes, edges and adjacency structure, so graph basics are assumed.",

        "Markov Decision Process":
            "Reinforcement learning methods such as policy gradients are defined over states, actions, rewards and transitions.",

        "Neural Networks":
            "The paper builds upon neural network architectures and assumes familiarity with their components.",

        "Attention":
            "The paper extends or relies upon attention mechanisms as a core modeling technique.",

        "Transformer":
            "Several ideas in the paper build directly upon the Transformer architecture.",
    }

    GENERIC_FALLBACK = "This concept provides foundational knowledge required by later sections of the paper."
    NOT_DISCUSSED = "Implied by the registry rule, not discussed in this paper."
    MAX_QUOTATIONS = 2

    def justify(
        self,
        paper: Paper,
    ) -> Paper:
        """Each justification is either backed by up to two exact quotations of the paper (about the prerequisite itself, then about a concept that needs it) with the page and section, or it says
        `NOT_DISCUSSED`. The static, paper-independent sentence of JUSTIFICATIONS is kept only as `generic_explanation`: background knowledge, never evidence from this paper."""
        paper.prerequisite_justifications.clear()
        sentences = self._sentences(paper)

        for prerequisite in paper.prerequisites:
            generic = self.JUSTIFICATIONS.get(prerequisite.concept, self.GENERIC_FALLBACK)
            direct = self._passages(sentences, [prerequisite.concept], "prerequisite")
            dependents = [item["concept"] for item in prerequisite.evidence if isinstance(item, dict) and item.get("concept")]
            indirect = self._passages(sentences, dependents, "dependent")
            quotations = (direct + [p for p in indirect if p["sentence"] not in {d["sentence"] for d in direct}])[: self.MAX_QUOTATIONS]
            if quotations:
                parts = [f"\u201c{q['sentence']}\u201d (page {q['page_number']}, {q['section'] or 'no section'}; about {q['about']})" for q in quotations]
                justification = f"{prerequisite.concept} is needed here. The paper says: " + " ".join(parts)
                basis = "paper_evidence"
            else:
                justification, basis = self.NOT_DISCUSSED, "registry_rule"
            paper.prerequisite_justifications.append(
                PrerequisiteJustification(
                    concept=prerequisite.concept,
                    justification=justification,
                    basis=basis,
                    evidence=quotations,
                    generic_explanation=generic,
                )
            )

        return paper

    @staticmethod
    def _sentences(paper):
        from backend.evidence import quotable_sentences

        return sorted(quotable_sentences(paper), key=lambda item: item[:3])  # paper order

    @classmethod
    def _passages(cls, sentences, names, relation):
        """The best quotable sentences that mention one of the registry concepts `names` (by name or alias), as exact quotations."""
        from backend.concepts.concept_registry import ConceptRegistry
        from backend.evidence import _pattern, passage_id, usefulness

        registry = {c.name: c for c in ConceptRegistry(custom=True).all()}
        found, seen = [], set()
        for name in dict.fromkeys(names):
            entry = registry.get(name)
            if entry is not None:
                pattern = _pattern(entry)
            else:  # a prerequisite subject that is not a registry concept (Probability, Calculus...): its own name as whole words
                pattern = re.compile(r"(?<![A-Za-z0-9])" + r"[\s\-]+".join(re.escape(word) for word in name.split()) + r"(?![A-Za-z0-9])", re.IGNORECASE)
            ranked = []
            for order, (_, _, _, section, sentence, number) in enumerate(sentences):
                key = " ".join(sentence.split()).casefold()
                if key not in seen and pattern.search(sentence):
                    ranked.append((-usefulness(sentence, section, pattern), order, section, sentence, number))
            ranked.sort(key=lambda item: item[:2])
            for _, _, section, sentence, number in ranked[: cls.MAX_QUOTATIONS]:
                seen.add(" ".join(sentence.split()).casefold())
                found.append({"passage_id": passage_id(section, sentence), "sentence": sentence, "page_number": number, "section": section, "about": name, "relation": relation})
        return found
