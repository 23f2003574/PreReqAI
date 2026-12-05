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
        names = self._own_names(sentences)

        for prerequisite in paper.prerequisites:
            generic = self.JUSTIFICATIONS.get(prerequisite.concept, self.GENERIC_FALLBACK)
            dependents = [item["concept"] for item in prerequisite.evidence if isinstance(item, dict) and item.get("concept") and item["concept"] != prerequisite.concept]
            quotations = self._graded(sentences, prerequisite.concept, dependents, names)
            grade = "none" if not quotations else "relation" if quotations[0]["relation"] == "relation" else "mention"
            if grade == "relation":
                parts = [f"\u201c{q['sentence']}\u201d (page {q['page_number']}, {q['section'] or 'no section'})" for q in quotations if q["relation"] == "relation"]
                justification, basis = f"{prerequisite.concept} is needed here. The paper says: " + " ".join(parts), "paper_evidence"
            elif grade == "mention":
                parts = [f"\u201c{q['sentence']}\u201d (page {q['page_number']}, {q['section'] or 'no section'})" for q in quotations]
                justification, basis = f"The paper mentions {prerequisite.concept} but does not say it is needed: " + " ".join(parts), "paper_mention"
            else:
                justification, basis = self.NOT_DISCUSSED, "registry_rule"
            paper.prerequisite_justifications.append(
                PrerequisiteJustification(concept=prerequisite.concept, justification=justification, basis=basis, evidence=quotations, generic_explanation=generic, evidence_grade=grade)
            )

        return paper

    @staticmethod
    def _sentences(paper):
        from backend.evidence import quotable_sentences

        return sorted(quotable_sentences(paper), key=lambda item: item[:3])  # paper order

    CUE = re.compile(r"\b(?:builds?\s+(?:up\s+)?on|built\s+(?:up\s+)?on|based\s+on|requires?|required|relies\s+on|rely\s+on|assum(?:es|ing|ed?)|presuppos\w*|depends?\s+on|prerequisites?|defined\s+in\s+terms\s+of|follows\s+from|derived\s+from|extends?)\b", re.IGNORECASE)
    _DEFINED_NAME = re.compile(r"((?:[A-Z][\w-]+\s+){1,5}[A-Z][\w-]+)\s*\(([A-Z][A-Za-z]{1,7})\)")

    @classmethod
    def _own_names(cls, sentences):
        """The phrases the paper defines with an abbreviation ("Direct Preference Optimization (DPO)") and the abbreviations themselves: the paper's own method and system names, whose words are not mentions of the subjects inside them."""
        found = set()
        for _, _, _, _, sentence, _ in sentences:
            for match in cls._DEFINED_NAME.finditer(sentence):
                found.update({match.group(1), match.group(2)})
        return sorted(found, key=len, reverse=True)

    @classmethod
    def _graded(cls, sentences, name, dependents, own_names):
        """Up to MAX_QUOTATIONS exact quotations about prerequisite `name`, best first, each graded: `relation` (the sentence mentions the prerequisite and a concept that needs it, or says in a dependency cue such as "builds on" or
        "assumes" that something rests on it) or `mention` (it only mentions it). A sentence is searched after the paper's own method names and any longer registry term that contains the prerequisite are removed, so "Optimization" in
        "Direct Preference Optimization" is not a mention, and a sentence that mentions only a dependent concept is never evidence for the prerequisite."""
        from backend.concepts.concept_registry import ConceptRegistry
        from backend.evidence import _pattern, passage_id, usefulness

        registry = {c.name: c for c in ConceptRegistry(custom=True).all()}

        def pattern_of(term):
            entry = registry.get(term)
            return _pattern(entry) if entry is not None else re.compile(r"(?<![A-Za-z0-9])" + r"[\s\-]+".join(re.escape(word) for word in term.split()) + r"(?![A-Za-z0-9])", re.IGNORECASE)

        pattern = pattern_of(name)
        longer = [t for entry in registry.values() for t in (entry.name, *entry.aliases) if entry.name != name and name.lower() in t.lower() and len(t) > len(name)]
        masks = [re.compile(r"(?<![A-Za-z0-9])" + r"[\s\-]+".join(re.escape(w) for w in re.split(r"[\s\-]+", m)) + r"(?![A-Za-z0-9])", re.IGNORECASE) for m in [*own_names, *longer] if m.lower() != name.lower()]
        needers = [pattern_of(d) for d in dict.fromkeys(dependents)]
        ranked, seen = [], set()
        for order, (_, _, _, section, sentence, number) in enumerate(sentences):
            key = " ".join(sentence.split()).casefold()
            masked = sentence
            for mask in masks:
                masked = mask.sub(" ", masked)
            if key in seen or not pattern.search(masked):
                continue
            seen.add(key)
            related = bool(cls.CUE.search(masked)) or any(p.search(masked) for p in needers)
            ranked.append((0 if related else 1, -usefulness(sentence, section, pattern), order, section, sentence, number))
        ranked.sort(key=lambda item: item[:3])
        return [{"passage_id": passage_id(section, sentence), "sentence": sentence, "page_number": number, "section": section, "about": name, "relation": "relation" if grade == 0 else "mention"}
                for grade, _, _, section, sentence, number in ranked[: cls.MAX_QUOTATIONS]]
