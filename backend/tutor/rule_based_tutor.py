from typing import Any
import functools
import re
import threading
from contextvars import ContextVar

from backend.concepts.concept_registry import ConceptRegistry
from backend.concepts.concept_explanation_engine import ConceptExplanationEngine

from .base_tutor import (
    BaseTutor,
)

from .quiz_bank import QUIZ_BANK, QUIZ_EXPLANATIONS

from .tutor_prompt_builder import (
    TutorPromptBuilder,
)

from .tutor_response import (
    TutorResponse,
)


def _normalise(value):
    return re.sub(r"[\s\-_]+", " ", value.lower())


def _name_pattern(name, plural=True):
    """A regex for `name` as a whole word in normalised text ('paragraphs' or 'improbable' is not 'probability'), with an
    optional plural s; the one spelling every question-matching rule shares."""
    return rf"(?<![a-z0-9]){re.escape(_normalise(name))}{'s?' if plural else ''}(?![a-z0-9])"


_QUIZ_SUBJECT = re.compile(r"(?<![a-z0-9])(?:on|about|for)\s+([a-z0-9][a-z0-9 ]{0,60}?)\s*$")
_QUIZ_GENERIC = frozenset({"the", "this", "that", "these", "those", "a", "an", "it", "my", "me", "all", "everything", "paper", "papers", "concept",
                           "concepts", "topic", "topics", "so", "far", "here", "now", "today", "again", "more", "some", "of", "in"})

_CONCEPT_POINTER = re.compile(r"\b(this|that|the) concept\b|\b(explain|describe) it\b", re.IGNORECASE)


@functools.lru_cache(maxsize=1)
def _alias_spellings():
    """{normalised alias: concept name} for every registry alias, longest alias first; built once, not per question."""
    spellings = {_normalise(alias): concept.name for concept in ConceptRegistry().all() for alias in concept.aliases}
    return tuple((re.compile(_name_pattern(spelling, plural=False), re.IGNORECASE), spellings[spelling])
                 for spelling in sorted(spellings, key=len, reverse=True))


def _canonical_question(question):
    """The question with registry alias spellings (SGD, backprop, RNN...) replaced by the concept's own name, so every
    matching rule (quiz, time, prerequisites, definitions) understands them as the detector does."""
    from .grounding import _VERSIONED_MODEL

    kept = _VERSIONED_MODEL.findall(question)  # "GPT-3.5" names a model, not the concept the alias "GPT" stands for: it is left as written (27 Dec 2026)
    text = _VERSIONED_MODEL.sub(lambda match: f"\x00{kept.index(match.group(0))}\x00", question)
    for pattern, name in _alias_spellings():
        text = pattern.sub(name, text)
    return re.sub("\x00(\\d+)\x00", lambda match: kept[int(match.group(1))], text)


PREREQUISITE_DEFINITIONS = {
    "Linear Algebra": "The mathematics of vectors, matrices and linear transformations.",
    "Probability": "The mathematics of uncertainty: how likely events are and how to reason about random outcomes.",
    "Calculus": "The mathematics of change: derivatives and gradients, and integrals.",
    "Information Theory": "The mathematics of information: entropy and KL divergence, which measure uncertainty and the distance between distributions.",
    "Optimization": "The mathematics of finding the best parameters: minimising a loss with gradient-based methods, and when they converge.",
    "Statistics": "The mathematics of learning from data: estimating quantities from samples, likelihood, bias and variance, and generalisation.",
    "Stochastic Processes": "Random quantities that evolve over time, such as Markov chains and noise added step by step, as used to describe diffusion.",
    "Neural Networks": "Models built from layers of simple units whose weights are learned from data by gradient descent.",
    "Graphs": "Structures of nodes connected by edges, used to model relationships between things.",
    "Markov Decision Process": "A framework for sequential decisions where an agent's actions change its state and earn rewards.",
}


class RuleBasedTutor(BaseTutor):
    """
    Temporary tutor used before the
    LLM tutor is introduced.
    """

    def __init__(self):

        self.prompt_builder = (
            TutorPromptBuilder()
        )

        # One tutor serves every session; the prompt of the last answer is kept per thread so a concurrent request
        # for another session can neither overwrite it nor be read through it.
        self._local = threading.local()

    @property
    def last_prompt(self) -> "str | None":
        return getattr(self._local, "last_prompt", None)

    @last_prompt.setter
    def last_prompt(self, value):
        self._local.last_prompt = value

    def answer(

        self,

        session,

        paper,

        context,

        question,

        mode,

    ):

        _EVIDENCE.set([])  # this answer's own evidence only

        self.last_prompt = self.prompt_builder.build(

            session,

            paper,

            context,

            question,

            mode,
        )

        asked = question  # the learner's own words: the passage search ranks the paper's sentences against them (an acronym such as "DPO" stays what the paper writes)
        question = _canonical_question(question)  # alias spellings resolved for the rule matchers (quiz, time, prerequisites, definitions)

        pointer = _CONCEPT_POINTER.search(question)
        topic = getattr(session, "active_concept", None)

        if pointer and topic:  # "Explain this concept" with a topic means that topic's concept

            question = question[:pointer.start()] + topic + question[pointer.end():]
            mark = _CONCEPT_POINTER.search(asked)
            asked = asked[:mark.start()] + topic + asked[mark.end():] if mark else question

        source, answer = "", ""
        for source, produce in (
            ("quiz", lambda: self._quiz_answer(paper, session, question)),
            ("time", lambda: self._concept_time_answer(_adapted_paper(paper, session), question)),
            ("resources", lambda: self._resources_answer(paper, question)),
            ("prerequisites", lambda: self._concept_prerequisites_answer(paper, question)),
            ("symbol", lambda: self._symbol_answer(paper, question)),
            ("equation", lambda: self._equation_answer(paper, question)),
            ("metadata", lambda: self._paper_metadata_answer(paper, question)),
            ("citation", lambda: self._citation_answer(paper, question)),
            ("section", lambda: self._section_answer(paper, question)),
            ("table", lambda: self._table_value_answer(paper, question) or self._table_word_answer(paper, question)),
            ("built_in", lambda: self._built_in_answer(paper, context, question)),
            ("overview", lambda: self._overview_answer(paper, question)),
            ("plan", lambda: self._study_plan_answer(_adapted_paper(paper, session), question)),
            ("pointer", lambda: self._name_a_concept_answer(paper) if pointer and not topic else ""),
        ):
            answer = produce()
            if answer:
                break
        else:
            source = ""
        from .grounding import asks_for_paper_value, asks_of_a_named_entity, binds_entities, verified_passages

        why: list[str] = []
        grounded = verified_passages(paper, asked, why=why) if source not in ("quiz", "time", "resources", "plan", "pointer", "prerequisites", "equation", "citation", "metadata", "section", "symbol", "table") else []  # the paper's own sentences that match the question, each verified against its page
        if source in ("built_in", "overview") and not grounded and asks_of_a_named_entity(asked):  # "What is the batch size for DPO?" of a paper that never says: not the definition of DPO (21 Dec 2026)
            answer = ""
        if source in ("built_in", "overview") and ("entity" in why or (not grounded and binds_entities(asked))):  # a value asked of a model the paper does not speak about ("How many experts does GPT-4 use?"): the concept's generic definition is not an answer to it
            answer = ""
        # A built-in definition or overview is the tutor's own text: when the paper also has sentences that match a question that is not just "what is X", they are quoted after it (a plan, time, resource,
        # prerequisite or quiz answer is never mixed with quotations). With no built-in answer the matching sentences are the answer; the paragraph-level retrieval is the fallback, and with neither the tutor abstains.
        if answer and source == "built_in" and grounded and asks_for_paper_value(asked):  # "What is the learning rate used in DPO?": the paper's own value is the answer, not the concept's generic definition
            answer, passages, extractive = "", grounded, self._quoted(paper, grounded)
        elif answer and source in ("built_in", "overview") and grounded and not _PURE_DEFINITION.match(_normalise(question)):
            answer = answer + "\n\n" + self._quoted(paper, grounded)
            passages, extractive = grounded, answer
        elif answer:
            passages, extractive = [], ""
        elif grounded:
            passages, extractive = grounded, self._quoted(paper, grounded)
        else:
            passages = [] if "subject" in why else list(getattr(context, "passages", None) or [])  # the paper never speaks to what the question asks about: the paragraph search must not quote it either
            extractive = self._extractive_answer(passages) if passages else ""
        unsupported = "" if answer or extractive or asks_of_a_named_entity(asked) else self._unsupported_concept_answer(question)  # a value asked of a named model is not a concept to look up in the registry

        sections = list(context.sections)
        if extractive:  # the sections the quoted passages come from, after any the retriever already named
            sections += [p["section"] for p in passages if p["section"] and p["section"] not in sections]

        quoted = self._citations(passages) if extractive else (list(_EVIDENCE.get()) if answer and source in ("equation", "citation", "metadata", "section", "symbol", "table") else [])
        return TutorResponse(
            citations=quoted,
            grounding="extractive" if extractive and quoted else ("evidence" if quoted else ""),
            answer=answer or extractive or unsupported or NO_EVIDENCE_ANSWER,
            confidence=0.5 if answer else (round(min(0.6, 0.3 + 0.3 * passages[0].get("coverage", 0.5)), 2) if extractive else 0.0),
            supporting_concepts=context.concepts,

            supporting_sections=sections,

            suggested_followups=[

                "Explain this concept",

                "Show prerequisite path",

                "Summarize this paper",
            ],
        )

    @staticmethod
    def _citations(passages):
        """The passages an answer quotes as structured citations, [{passage_id, quote, sentence, page_number, section}], copied from the stored passages and never composed: a paragraph-level passage is cited by its
        paragraph id with its own text. A passage without text or without an identifier is not cited, so nothing is invented (20 Dec 2026)."""
        cited, seen = [], set()
        for passage in passages:
            text = " ".join(str(passage.get("sentence") or passage.get("text") or "").split())
            identifier = passage.get("passage_id") or passage.get("paragraph_id")
            if not text or identifier in (None, "") or (identifier, text) in seen:
                continue
            seen.add((identifier, text))
            cited.append({"passage_id": str(identifier), "quote": text, "sentence": text, "page_number": passage.get("page_number"), "section": passage.get("section") or ""})
        return cited

    @staticmethod
    def _quoted(paper, passages):
        """The quotations, followed by what their citation markers refer to in the paper's parsed bibliography (reading_list.resolve_markers; a number the bibliography lacks is said to be unresolved)."""
        from backend import reading_list

        resolved = reading_list.resolve_markers(paper, [passage["sentence"] for passage in passages])
        return RuleBasedTutor._grounded_quotations(passages) + (f"\nCitations in these quotations: {resolved}." if resolved else "")

    @staticmethod
    def _grounded_quotations(passages):
        """The verified sentences quoted word for word with their section and page; only the framing line and the labels are the tutor's own words."""
        lines = [EXTRACTIVE_PREFIX + ", so here is what the paper itself says that matches your question. The quotations are the paper's own words, not an explanation by the tutor; check them in context."]
        for number, passage in enumerate(passages, start=1):
            where = f"section \"{passage['section']}\"" if passage["section"] else "an untitled section"
            page = f", page {passage['page_number']}" if passage.get("page_number") else ""
            lines.append(f"{number}. From {where}{page}: \u201c{' '.join(passage['sentence'].split())}\u201d")
        return "\n".join(lines)

    @staticmethod
    def _extractive_answer(passages):
        """The retrieved passages quoted word for word, each with the section and paragraph it comes from. Only the framing line and the
        labels are the tutor's own words: everything inside the quotation marks is the paper's, and no explanation is added to it."""
        lines = [EXTRACTIVE_PREFIX + ", so here is what the paper itself says that matches your question. "
                 "The quotations are the paper's own words, not an explanation by the tutor; check them in context."]
        for number, passage in enumerate(passages, start=1):
            where = f"section \"{passage['section']}\"" if passage["section"] else "an untitled section"
            page = f", page {passage['page_number']}" if passage.get("page_number") else ""  # a session saved before pages were recorded has none
            lines.append(f"{number}. From {where}{page}, paragraph {passage['paragraph_id']}: \u201c{passage['text']}\u201d")
        return "\n".join(lines)

    @staticmethod
    def _quiz_answer(paper, session, question):
        """'Quiz me on Softmax' -> that concept's practice questions with their answers; with no concept named, the
        paper's own concepts that have questions. Empty for a question that does not ask for a quiz."""

        text = _normalise(question)

        if not re.search(r"(?<![a-z0-9])(quiz|test me|self test)(?![a-z0-9])", text):
            return ""

        named = [name for name in QUIZ_BANK if re.search(_name_pattern(name), text)]
        # 'Self-Attention' contains 'Attention': a concept named only inside a longer named concept is not named itself
        named = [name for name in named
                 if not any(other != name and _normalise(name) in _normalise(other) for other in named)]
        # prerequisites such as Calculus or Probability are named in questions too, but have no questions of their own
        known_names = [*ConceptExplanationEngine.EXPLANATIONS, *PREREQUISITE_DEFINITIONS]
        mentioned = [name for name in dict.fromkeys(known_names) if re.search(_name_pattern(name), text)]

        if mentioned and not named:
            return "There are no practice questions yet for " + ", ".join(mentioned) + "."

        # the session's topic (ask --topic / the `topic` field) scopes the quiz like it scopes every other answer
        topic = getattr(session, "active_concept", None)

        # "Quiz me on Quantum Gravity": a topic PreReqAI does not know is not answered with questions about other concepts
        wanted = _QUIZ_SUBJECT.search(text)
        if wanted and not named and not topic and set(wanted.group(1).split()) - _QUIZ_GENERIC:
            return f"I can't quiz you on '{wanted.group(1)}': it is not a concept PreReqAI supports. Ask for a quiz on a concept from the study plan, or say 'quiz me'."

        if topic and not named:
            if topic not in QUIZ_BANK:
                return f"There are no practice questions yet for {topic}."
            named = [topic]

        topics = named or [c.name for c in getattr(paper, "concepts", []) if c.name in QUIZ_BANK]

        if not topics:
            return "There are no practice questions yet for this paper."

        lines = []
        for name in topics:
            for number, item in enumerate(QUIZ_BANK[name], 1):
                why = QUIZ_EXPLANATIONS.get((name, item["question"]))
                lines.append(f"{name} Q{number} ({item['difficulty']}): {item['question']} Answer: {item['answer']}" + (f" Why: {why}" if why else ""))

        return " ".join(lines)

    @staticmethod
    def _built_in_answer(paper, context, question):
        """Answer from the analysis already computed (definitions and
        prerequisite justifications) for the concepts the question is about."""

        text = _normalise(question)

        discussed = {e.concept for e in getattr(paper, "concept_explanations", [])}
        reasons = {
            # a concept the paper itself explains is answered with its definition and the plain reason; the paper's own sentences are quoted by the grounded path. A prerequisite the paper does not explain is
            # answered with the justification, which quotes the paper where it can
            j.concept: (getattr(j, "generic_explanation", "") or j.justification) if j.concept in discussed else j.justification
            for j in getattr(paper, "prerequisite_justifications", [])
        }

        # a prerequisite the paper never names (Probability, Calculus...) has no paper-concept explanation
        # (and a prerequisite that is itself a registry concept, such as Attention behind a graph attention paper,
        # is explained from the same built-in definitions the paper's own concepts use)
        definitions = {
            name: PREREQUISITE_DEFINITIONS[name] if name in PREREQUISITE_DEFINITIONS else ConceptExplanationEngine.EXPLANATIONS[name][0]
            for name in reasons
            if name in PREREQUISITE_DEFINITIONS or name in ConceptExplanationEngine.EXPLANATIONS
        }

        definitions.update({
            e.concept: e.definition
            for e in getattr(paper, "concept_explanations", [])
        })

        asked = []

        # Longest names first and each match is removed, so "self-attention" does not also
        # answer for "Attention" and "paragraphs" or "improbable" match no concept at all.
        # Registry aliases (SGD, backprop, CNN...) are spellings the detector already treats as the same concept.
        spellings = {name: name for name in {**definitions, **reasons}}
        for concept in ConceptRegistry().all():
            if concept.name in spellings:
                spellings.update({alias: concept.name for alias in concept.aliases})

        from .grounding import without_versioned_models

        text = without_versioned_models(text)  # "GPT-3.5" is a model, not the concept the alias "GPT" stands for (27 Dec 2026)
        for spelling in sorted(spellings, key=len, reverse=True):
            name = spellings[spelling]
            pattern = _name_pattern(spelling)
            if re.search(pattern, text):
                if name not in asked:
                    asked.append(name)
                text = re.sub(pattern, " ", text)

        for name in context.concepts:
            if name not in asked and name in definitions:
                asked.append(name)

        parts = []

        for name in asked:
            if name in definitions:
                parts.append(f"{name}: {definitions[name]}")
            if name in reasons:
                parts.append(f"Why it is needed here: {reasons[name]}")

        return " ".join(parts)

    _DEFINITION_QUESTION = re.compile(
        r"^\s*(?:what\s+(?:is|are)|what's|explain|define|tell\s+me\s+about)\s+(?:an?\s+|the\s+)?(?P<name>[^?.!]+?)\s*[?.!]*\s*$",
        re.IGNORECASE,
    )

    @staticmethod
    def _unsupported_concept_answer(question):
        """A definition question nothing built-in could answer: name the concept as unsupported instead of leaving only the
        generic placeholder. No definition or prerequisite is invented for it."""

        match = RuleBasedTutor._DEFINITION_QUESTION.match(question or "")

        if not match:
            return ""

        name = match.group("name").strip()

        if not name or re.match(r"(this|that|these|those|it|them|paper|the paper)\b", name, re.IGNORECASE):
            return ""
        from .grounding import _SETTING

        if _ASKS_A_SETTING.search(name) or _SETTING.search(name):  # "the window size", "the beam size": the value of a setting, not a concept to define (24 Dec 2026), so the plain no-evidence answer
            return ""

        registered = {*PREREQUISITE_DEFINITIONS, *ConceptExplanationEngine.EXPLANATIONS}
        for concept in ConceptRegistry().all():
            registered.add(concept.name)
            registered.update(concept.aliases)

        text = _normalise(name)
        if any(re.search(_name_pattern(spelling), text) for spelling in registered):
            return ""  # a registered concept the paper does not discuss: not "unsupported", so keep the plain placeholder

        return (f"'{name}' is not in PreReqAI's built-in concept registry, so there is no built-in definition or "
                f"prerequisite information for it. A tutoring model has not yet been configured.")

    @staticmethod
    def _concept_prerequisites_answer(paper, question):
        """'Which prerequisites does Softmax need?' -> what that paper concept builds on (the same rules as the
        prerequisite tree), with the ones the learner has already studied or knows marked."""
        from backend.prerequisites.prerequisite_detector import PrerequisiteDetector

        text = _normalise(question)

        if not re.search(r"\b(prerequisites?|prereqs?|depends?|requires?|builds? on|does (?:(?!not\b|n\'t).)* needs?\b(?!\s+(?:an?|the)\b)|needs? to (know|understand))\b", text):
            return ""

        rules = PrerequisiteDetector.PREREQUISITE_RULES
        detected = {concept.name for concept in getattr(paper, "concepts", [])}
        # Longest names first and each match removed, as in _built_in_answer: "self-attention" is not "attention".
        named = []
        for name in sorted((n for n in detected if rules.get(n)), key=len, reverse=True):
            pattern = _name_pattern(name)
            if re.search(pattern, text):
                named.append(name)
                text = re.sub(pattern, " ", text)

        done = RuleBasedTutor._studied(paper)
        known = {item.concept for item in getattr(paper, "missing_prerequisites", []) if item.satisfied}

        def label(prerequisite):
            return f"{prerequisite} (studied)" if prerequisite in done else f"{prerequisite} (known or covered)" if prerequisite in known else prerequisite

        return " ".join(f"{name} builds on {', '.join(label(p) for p in rules[name])}." for name in named)

    @staticmethod
    def _concept_time_answer(paper, question):
        """'How long will calculus take?' -> the planned hours for that concept (not its definition, nor the whole plan's)."""
        text = _normalise(question)
        if not re.search(r"\b(how (long|many hours|many days|much time)|hours?|time (to|will|does|needed))\b", text):
            return ""
        plan = sorted(getattr(paper, "learning_plan", []), key=lambda step: -len(step.concept))
        for step in plan:
            pattern = _name_pattern(step.concept, plural=False)
            if re.search(pattern, text):
                done = " You have already studied it." if step.concept in RuleBasedTutor._studied(paper) else ""
                again = " It is planned again: you said you know it, but your assessed answers showed gaps." if getattr(step, "reinstated", False) else ""
                return f"{step.concept}: about {step.estimated_hours} hours of study.{again}{done}"
        # A concept the learner already knows (or the paper covers) is not in the plan, so it has no hours: say so rather than
        # falling through to its definition, which does not answer "how long".
        satisfied = sorted(
            (item.concept for item in getattr(paper, "missing_prerequisites", []) if item.satisfied),
            key=len, reverse=True,
        )
        for name in satisfied:
            if re.search(_name_pattern(name, plural=False), text):
                return f"{name}: no study time needed. You already know it or the paper covers it, so it is not in your study plan."
        return ""

    @staticmethod
    def _resources_answer(paper, question):
        """'Which resources/courses should I use for X?' -> the curated study link(s) already in the analysis:
        the named concept's, or every concept still to study (in study order) when none is named."""

        text = _normalise(question)

        if not re.search(r"\b(resources?|courses?|tutorials?|where (can|do|should) i (learn|study))\b", text):
            return ""

        resources = list(getattr(paper, "learning_resources", []))
        named = [r for r in resources if re.search(_name_pattern(r.concept, plural=False), text)]
        if not named:  # a prerequisite that needs no study (marked known, or covered by the paper) has no resource: say why
            for item in sorted(getattr(paper, "missing_prerequisites", []), key=lambda item: -len(item.concept)):
                if item.satisfied and re.search(_name_pattern(item.concept, plural=False), text):
                    return f"{item.concept} is not in your study plan, so there is no resource to suggest for it: {item.reason}."
        if not named:  # a registry concept that is not a plan subject has its own curated link
            from backend.resources.learning_resource_recommender import LearningResourceRecommender

            own = [(name, link) for name, link in LearningResourceRecommender.CONCEPT_RESOURCES.items() if re.search(_name_pattern(name, plural=False), text)]
            if own:
                return "Suggested resources: " + "; ".join(f"{name}: {link[0]} ({link[1]}, ~{link[3]} h) {link[2]}" for name, link in own) + "."
        if named:
            chosen = named
        else:
            done = RuleBasedTutor._studied(paper)
            order = {step.concept: step.order for step in getattr(paper, "learning_plan", [])}
            chosen = sorted((r for r in resources if r.concept not in done), key=lambda r: order.get(r.concept, len(order) + 1))
        if not chosen:
            return ""
        listed = "; ".join(f"{r.concept}: {r.title} ({r.provider}, ~{r.estimated_hours} h) {r.url}" for r in chosen)
        return f"Suggested resources: {listed}."

    @staticmethod
    def _studied(paper):
        return {item.concept for item in getattr(paper, "study_progress", []) if item.completed}

    @staticmethod
    def _nothing_detected(paper):
        """True when the analysis ran (readiness was evaluated) and found no concept at all: its empty plan says nothing."""
        readiness = getattr(paper, "readiness", None)
        return readiness is not None and readiness.total_concepts == 0 and not getattr(paper, "concepts", None)

    @staticmethod
    def _overview_answer(paper, question):
        """'Summarize the paper' -> an overview built from the analysis (concepts, difficulty, preparation and readiness);
        it is not a generated summary of the paper's text."""

        if not re.search(r"\b(summari[sz]e|summary|overview)\b", _normalise(question)):
            return ""

        concepts = [c.name for c in getattr(paper, "concepts", [])]
        if not concepts:
            return NO_CONCEPTS_ANSWER if RuleBasedTutor._nothing_detected(paper) else ""

        shown = ", ".join(concepts[:8]) + (f" and {len(concepts) - 8} more" if len(concepts) > 8 else "")
        parts = [f"{getattr(getattr(paper, 'metadata', None), 'title', None) or 'This paper'} covers {len(concepts)} concept{'s' if len(concepts) != 1 else ''}: {shown}."]

        difficulty = getattr(paper, "difficulty", None)
        if difficulty is not None:
            parts.append(f"Difficulty: {difficulty.level}.")

        done = RuleBasedTutor._studied(paper)
        hours = sum(step.estimated_hours for step in getattr(paper, "learning_plan", []) if step.concept not in done)
        from backend import math_plan

        maths = round(sum(step["estimated_hours"] for step in math_plan.paper_steps(paper) if step["concept"] not in done), 2)  # the plan and its calendar count the mathematics steps too
        if hours or maths:
            parts.append(f"Preparation left: about {round(hours + maths, 2):g} hours{f', {maths:g} of them on the mathematics its equations use' if maths else ''}.")

        readiness = getattr(paper, "readiness", None)
        if readiness is not None:
            parts.append(f"Readiness: {readiness.status} ({readiness.completed_concepts} of {readiness.total_concepts} planned concepts ready).")

        parts.append("This overview comes from the paper's analysis, not a generated summary of its text.")
        return " ".join(parts)

    @staticmethod
    def _name_a_concept_answer(paper):
        """'Explain this concept' with no concept in focus (no topic): say how to pick one, instead of the placeholder."""

        names = [c.name for c in getattr(paper, "concepts", [])]

        if not names:
            return ""

        return ("Name the concept to explain, for example 'What is " + names[0] + "?', or ask with that concept as the topic. "
                "Concepts in this paper: " + ", ".join(names) + ".")

    @staticmethod
    def _paper_metadata_answer(paper, question):
        """Questions about the paper itself: its title, how many authors it has, where and when it was published and its arXiv identifier. Answered from the PDF's metadata and the paper's
        first pages (a venue line such as '37th Conference on ... (NeurIPS 2023)' and the arXiv stamp), each cited; when neither states it, the answer says so. Never from passage search, which
        could quote a dataset example (DPO's appendix has a Reddit post with a TITLE: line). "Who are the authors?" keeps its own route (_citation_answer)."""
        text = question.strip()
        kind = next((name for name, pattern in _METADATA_QUESTIONS if pattern.search(text)), None)
        if kind is None:
            return ""
        metadata = getattr(paper, "metadata", None)
        title = " ".join((getattr(metadata, "title", "") or "").split())
        authors = [name.strip() for name in re.split(r",|\band\b", getattr(metadata, "author", "") or "") if name.strip()]
        front = "\n".join(getattr(page, "text", "") or "" for page in (getattr(paper, "pages", None) or [])[:2])
        venue = _VENUE_LINE.search(front)
        stamp = _ARXIV_STAMP.search(front)
        if kind == "title":
            if not title:
                return "The PDF's metadata gives no title, and I do not guess one from the text."
            _cite("metadata~title", title, None, "PDF metadata")
            return f"The paper's title is “{title}” (as given in the PDF's metadata)."
        if kind == "count":
            if not authors:
                return "The PDF's metadata lists no authors, so I cannot count them; I do not guess them from the text."
            _cite("metadata~authors", ", ".join(authors), None, "PDF metadata")
            return f"The paper has {len(authors)} author{'s' if len(authors) != 1 else ''} in the PDF's metadata: {', '.join(authors)}."
        if kind == "arxiv":
            if not stamp:
                return "The paper's first pages carry no arXiv identifier, so I will not guess one."
            _cite("page~arxiv", stamp.group(0), stamp_page(paper, stamp.group(0)), "")
            return f"Its arXiv identifier is {stamp.group('id')}{stamp.group('version') or ''} (the stamp on its first page: “{stamp.group(0)}”)."
        parts = []
        if venue:
            _cite("page~venue", venue.group(0), stamp_page(paper, venue.group(0)), "")
            parts.append(f"it states that it appeared at {venue.group('name').strip()} ({venue.group('short')} {venue.group('year')}): “{venue.group(0)}”")
        if stamp and stamp.group("date"):
            _cite("page~arxiv", stamp.group(0), stamp_page(paper, stamp.group(0)), "")
            parts.append(f"its arXiv version {stamp.group('id')}{stamp.group('version') or ''} is dated {stamp.group('date')}")
        if kind == "venue" and not venue:
            return "The paper's first pages do not state a conference or journal" + (f"; {parts[0]}" if parts else "") + ", so I will not guess where it was published."
        if not parts:
            return "The paper's first pages state neither a venue nor a date, so I will not guess when it was published."
        return "From the paper's first page: " + "; ".join(parts) + "."

    @staticmethod
    def _table_word_answer(paper, question):
        """A setting held as a word ("What optimizer was used for WHAS?" -> "adam"): the cell of a settings table whose row and column the question both names in full. '' for any other question, a comparison or a ranking included."""
        from backend.evidence import table_row_passages, verify_table_row

        def key(text):
            return " ".join(re.findall(r"[a-z0-9]+", str(text).lower()))

        if _TABLE_SUPERLATIVE.search(question) or _TABLE_COMPARISON.search(question) or _TABLE_DIFFERENCE.search(question) or _YES_NO.match(question):
            return ""
        asked = f" {key(question)} "
        found = {}
        for row in table_row_passages(paper, words=True):
            label, headers, cells = row.get("row_label") or "", row.get("headers") or [], row.get("cells") or []
            if not key(label) or f" {key(label)} " not in asked or not _SETTINGS_CAPTION.search(str(row.get("sentence") or "")[:160]) or len(cells) not in (len(headers), len(headers) + 1):
                continue
            for header, value in zip(headers[1:] if len(cells) == len(headers) else headers, cells[1:]):
                if key(header) and f" {key(header)} " in asked and re.search(r"[A-Za-z]", str(value)) and not re.search(r"\d", str(value)) and verify_table_row(paper, row):
                    found[(row.get("table"), label, header)] = (len(key(header)), row, header, value)
        if not found:
            return ""
        longest = max(size for size, *_ in found.values())  # "Sim Linear" and not a column "Linear" of the same name
        best = [entry for entry in found.values() if entry[0] == longest]
        if len(best) != 1:
            return ""
        _, row, header, value = best[0]
        return f"{value}: Table {row['table']} (page {row['page_number']}), row {_plain(row['row_label'])}, column {_plain(header)}."

    @staticmethod
    def _table_value_answer(paper, question):
        """A results-table figure asked of a named row and column (26 Dec 2026): "What does Mixtral 8x7B score on MMLU?" -> Table 2's row "Mixtral 8x7B", column "MMLU": 70.6%. Both the row's
        label and the column's header must be named in the question (as whole words, a model's size included, so "LLaMA 2 7B" is not "LLaMA 2 70B"); a table given the other way round (a benchmark per
        row, a model per column) is read the same way. Only rows table_search found and verified against the page are used; a benchmark the paper's tables lack gets '' (the other answers)."""
        from backend import retrieval

        def key(text):
            return " ".join(re.findall(r"[a-z0-9]+", re.sub(r"\([^)]*\)", " ", str(text)).replace("-", "").replace("\u2113", "l").lower()))

        asked = f" {key(question)} "
        spoken = asked
        asked, spelled_out = _with_header_aliases(paper, asked, key)
        superlative = _TABLE_SUPERLATIVE.search(question)
        if superlative:  # "Which is best on GSM8K?", "Which model benefits most from chain of thought on GSM8K?" (25 Dec 2026)
            return RuleBasedTutor._table_superlative_answer(paper, question, superlative, asked, key)
        rows = retrieval.table_search(paper, question, limit=8)
        comparing = bool(_TABLE_COMPARISON.search(question) or _TABLE_DIFFERENCE.search(question))
        if comparing or _TABLE_LOOSE.search(question) or _delta_asked(question) or _conditions_named(question) or not rows:  # "How does X do on Y?", "Which scores higher ...?": every verified row of the paper's tables, not only the search's (27 Dec 2026)
            from backend.evidence import table_row_passages, verify_table_row

            seen = {row["passage_id"] for row in rows}
            rows = rows + [row for row in table_row_passages(paper) if row["passage_id"] not in seen and verify_table_row(paper, row)]

        def _other_size(prefix, label):
            """True when the question names `prefix` followed by a size or version that differs from the one the label has after it."""
            after = asked.split(f" {prefix} ", 1)[1].split()[:1] if f" {prefix} " in asked else []
            return bool(after) and bool(_MODEL_SIZE.match(after[0])) and after[0] != (label[len(prefix):].split() or [""])[0]

        def _decimal_version(prefix):
            """True when the question writes the version after `prefix` with a decimal point ("GPT-3.5" for the prefix "gpt3"): a version of its own, not the one `prefix` ends with (29 Dec 2026)."""
            tail = re.search(r"\d+$", prefix)
            if tail is None:
                return False
            letters = prefix[:tail.start()].replace(" ", "")
            return bool(letters) and bool(re.search(rf"(?<![\w]){re.escape(letters)}[\s-]?{tail.group(0)}\.\d", question, re.IGNORECASE))

        def _other_version(prefix, label):
            """True when the question names `prefix` followed by a version number ("LLaMA 2") that differs from the one the label has after it ("LLaMA 1 33B") (25 Dec 2026)."""
            if _decimal_version(prefix):
                return True
            after = asked.split(f" {prefix} ", 1)[1].split()[:1] if f" {prefix} " in asked else []
            own = label[len(prefix):].split()[:1]
            return bool(after and own) and bool(re.fullmatch(r"\d+(?:\.\d+)?", after[0])) and bool(re.fullmatch(r"\d+(?:\.\d+)?", own[0])) and after[0] != own[0]

        def versioned(label, labels):
            """True when the question names the label's unversioned family with a version and the same size ("GPT-3 175B" for the row "GPT 175B"), the paper itself names that
            version of the family ("GPT-3"), and no row of the table has the versioned name: the paper's own table shortens the family name (25 Dec 2026)."""
            words = key(label).split()
            if len(words) != 2 or not _MODEL_SIZE.match(words[1]) or not re.fullmatch(r"[a-z]+", words[0]):
                return False
            hit = re.search(rf" {re.escape(words[0])} ?(\d+(?:\.\d+)?) {re.escape(words[1])} ", asked)  # "GPT-3 175B", "GPT3 175B", "GPT 3 175B"
            if not hit or any(key(other).startswith(f"{words[0]}{hit.group(1)} ") for other in labels):
                return False
            return _names_version(paper, words[0], hit.group(1))

        def named(label, labels):
            """The row label as the question names it: whole, or by a family name that begins exactly one label of the table ("Mixtral" -> "Mixtral 8x7B"); None otherwise."""
            if f" {key(label)} " in asked or versioned(label, labels):
                return True
            words = key(label).split()
            prefixes = [" ".join(words[:n]) for n in range(len(words) - 1, 0, -1)]
            hit = next((p for p in prefixes if len(p) > 2 and f" {p} " in asked), None)
            if hit is not None and _other_size(hit, key(label)):
                return False  # "Mixtral 8x22B" names a size the row "Mixtral 8x7B" does not have (28 Dec 2026)
            if hit is not None and _decimal_version(hit):
                return False  # "GPT-3.5" is not the row "GPT-3 175B" (29 Dec 2026)
            if hit is not None and not re.search(r"\d", " ".join(words[len(hit.split()):])):
                return False  # a family name leaves a size or a version ("Mixtral" -> "8x7B"); "ARC" does not name the row "ARC Challenge" (29 Dec 2026)
            return hit is not None and sum(key(other).startswith(hit + " ") or key(other) == hit for other in labels) == 1

        found: list = []
        wanted: set = set()
        setting_note = ""
        def condition_only(row):  # "Standard prompting" (Table 6's ablation row) is a setting, not a model (26 Dec 2026)
            words = _qualifier_words(row.get("row_label") or "")
            return bool(words) and words <= {"standard", "cot", "extcalc"}

        plain_rows = [r for r in rows if not condition_only(r)]
        model_asked = any(len(first) > 2 and f" {first} " in asked for first in {key(r.get("row_label") or "").split()[0] for r in plain_rows if key(r.get("row_label") or "")})
        for batch in (plain_rows, [] if model_asked else [r for r in rows if condition_only(r)]):  # a row naming only a setting is read last, and not when the question names a model
            if found:
                break
            for row in batch:
                label, headers, cells = row.get("row_label") or "", row.get("headers") or [], row.get("cells") or []
                if len(cells) != len(headers) + 1 and len(cells) != len(headers):
                    continue
                labels = [r.get("row_label") or "" for r in rows if r.get("table") == row.get("table")]
                if not key(label) or not named(label, labels):
                    continue
                values = cells[1:] if len(cells) == len(headers) + 1 else cells
                values = [_DELTA_AFTER.sub("", str(v)) for v in values]  # "46.9 (+31.3)": a condition row's figure printed with its gain over the row above (25 Dec 2026)
                for header, value in zip(headers, values):
                    if _GENERIC_HEADER.match(key(header)) or key(value) == key(label) or _BARE_SIZE.match(str(value).strip()):
                        continue  # the row-label column ("Model") or the model's size ("13B") is not a result (27 Dec 2026)
                    if key(header) and (f" {key(header)} " in asked or (comparing and re.search(r"\d", key(header)) and named(header, [h for h in headers if key(h)]) and _family_follows(asked, key(header)) and len(cells) == len(headers) + 1 and header not in label))\
                            and key(header) != key(label) and re.search(r"\d", str(value)):  # a model per column (Mixtral's Table 3) is named by its family too: "Mixtral" is the column "Mixtral 8x7B" (29 Dec 2026)
                        found.append((-len(key(label)) - len(key(header)), row, header, value))
        if found:  # "French Arc-c", "with an external calculator": a word of the question that names a table's group, condition or sub-column must be in the figure's own (28 Dec 2026)
            from backend.evidence import table_row_passages, verify_table_row

            every = [r for r in table_row_passages(paper) if verify_table_row(paper, r)]
            vocabulary = set().union(*(_qualifier_words(" ".join([*re.findall(r"\(([^)]*)\)", r.get("row_label") or ""), *(r.get("headers") or []),
                                                                  *(c for pairs in (r.get("values") or {}).values() for c, _ in pairs)])) for r in every)) if every else set()
            vocabulary -= (set().union(*(_qualifier_words(re.sub(r"\([^)]*\)", "", r.get("row_label") or "")) for r in every)) if every else set()) - {"standard", "cot", "extcalc"}
            wanted = _qualifier_words(question) & vocabulary
            names = set().union(*(set(key(item[1].get("row_label") or "").split()) | set(key(item[2]).split()) for item in found))
            before = {spoken[:at].split()[-1] for item in found for part in (key(item[1].get("row_label") or ""), key(item[2])) if part and (at := spoken.find(f" {part} ")) > 0}
            wanted = (wanted - names) | {w for w in before if w not in _QUALIFIER_STOP and w not in names and not w.isdigit()}  # "Japanese MMLU": a word right before the benchmark qualifies it
            wanted -= spelled_out
            if wanted:
                labels_of = {(r.get("table"), r.get("row_label")) for r in rows}
                for r in every:  # the qualified row or column may be in a table the search did not return
                    if (r.get("table"), r.get("row_label")) in labels_of or not named(r.get("row_label") or "", [o.get("row_label") or "" for o in every if o.get("table") == r.get("table")]):
                        continue
                    values = (r.get("cells") or [])[1:] if len(r.get("cells") or []) == len(r.get("headers") or []) + 1 else []
                    for header, value in zip(r.get("headers") or [], values):
                        if key(header) and f" {key(header)} " in asked and re.search(r"\d", str(value)) and not _GENERIC_HEADER.match(key(header)):
                            found.append((-len(key(r.get("row_label") or "")) - len(key(header)), r, header, value))

            def missing(item):
                row, header = item[1], item[2]
                own = _qualifier_words(" ".join([row.get("row_label") or "", header, *(c for c, _ in (row.get("values") or {}).get(header, []))]))
                return wanted - own

            def unasked(item):
                return bool(re.search(r"\([^)]*\)", item[1].get("row_label") or "")) and not (_qualifier_words(" ".join(re.findall(r"\(([^)]*)\)", item[1].get("row_label") or ""))) & wanted)

            shots = {int(n) for n in re.findall(r"\b(\d+)[\s-]*shots?\b", question, re.IGNORECASE)}
            if shots:  # "MMLU 5-shot": the setting the table's label gives ("HellaSwag (10-shot)") or the paper's text states for the benchmark ("MMLU [16] (5-shot)") (25 Dec 2026)
                text = " ".join(_flat_text(getattr(page, "text", "")) for page in getattr(paper, "pages", None) or [])

                def bench_of(item):
                    label = item[1].get("row_label") or ""
                    return re.sub(r"\s*\([^)]*\)$", "", label if re.search(r"\(\d+-shot\)", label) else item[2]).strip()  # a table with a benchmark per row (Mixtral's Table 3)

                def setting_of(item):
                    own = {int(n) for n in re.findall(r"\((\d+)-shot\)", f"{item[1].get('row_label') or ''} {item[2]}")}
                    if own:
                        return own
                    bench = bench_of(item)
                    return {int(n) for n in re.findall(rf"(?<![\w-]){re.escape(bench)}(?:\s*\[\d+(?:,\s*\d+)*\])?\s*\((\d+)-shot", text, re.IGNORECASE)}

                settings = [(item, setting_of(item)) for item in found]
                matching = [item for item, said in settings if said == shots]
                if matching:
                    found = matching
                    wanted = wanted - {"shot"} - {str(n) for n in shots}
                    benches = sorted({bench_of(item) for item in matching})
                    setting_note = "; ".join(f"the paper evaluates {bench} {next(iter(shots))}-shot" for bench in benches)
                elif any(said for _, said in settings):
                    item, said = next((item, said) for item, said in settings if said)
                    bench = bench_of(item)
                    return (f"The paper evaluates {bench} {', '.join(f'{n}-shot' for n in sorted(said))}, not {', '.join(f'{n}-shot' for n in sorted(shots))}, "
                            "so its table has no figure for the setting you asked about.")
            found.sort(key=lambda item: (len(missing(item)), unasked(item), item[0]))
            between_models = bool(_TABLE_DIFFERENCE.search(question)) and not (_qualifier_words(question) & {"cot", "standard", "extcalc"})  # "How many points lower is Mistral 7B than Mixtral?": two models, not two conditions (29 Dec 2026)
            compared = _conditions_named(question) if comparing else []  # "Is chain of thought better than standard for PaLM 540B on GSM8K?": two conditions of one figure (29 Dec 2026)
            if (_delta_asked(question) and not between_models) or len(compared) >= 2:  # "How much does chain of thought improve PaLM 540B on GSM8K?": the change between two conditions of one figure (25 Dec 2026)
                pool = list(found)
                for r in every:  # each condition's figure, in whichever table the search did not return
                    cells_of = r.get("cells") or []
                    if not named(r.get("row_label") or "", [o.get("row_label") or "" for o in every if o.get("table") == r.get("table")]):
                        continue
                    for header, value in zip(r.get("headers") or [], cells_of[1:] if len(cells_of) == len(r.get("headers") or []) + 1 else []):
                        if key(header) and f" {key(header)} " in asked and re.search(r"\d", str(value)) and not _GENERIC_HEADER.match(key(header)):
                            pool.append((0, r, header, value))
                if len(compared) >= 2:
                    return RuleBasedTutor._table_condition_comparison(pool, compared, question)
                return RuleBasedTutor._table_delta_answer(pool, wanted, question)
            if missing(found[0]):
                row, header = found[0][1], found[0][2]
                bare_header = re.sub(r"\s*\([^)]*\)", "", header).strip()
                return (f"The paper's tables give {_plain(row['row_label'])}'s {bare_header} only without “{', '.join(sorted({'extcalc': 'external calculator', 'cot': 'chain of thought'}.get(w, w) for w in missing(found[0])))}”: "
                        f"I found no row or column for that, so I will not give the unqualified figure as its answer.")
            found = [item for item in found if not missing(item)]
        if not found:
            sized = sorted({r["row_label"] for r in rows for n in range(1, 4) if (p := " ".join(key(r.get("row_label", "")).split()[:n])) and len(p) > 2 and len(key(r.get("row_label", "")).split()) > n
                            and _other_size(p, key(r.get("row_label", ""))) and not any(key(o.get("row_label", "")).startswith(p) and f" {key(o.get('row_label', ''))} " in asked for o in rows)})
            if sized:
                asked_name = next(f"{p} {asked.split(f' {p} ', 1)[1].split()[0]}" for r in rows for n in range(1, 4) if (p := " ".join(key(r.get("row_label", "")).split()[:n])) and r["row_label"] in sized and _other_size(p, key(r["row_label"])))
                return f"The paper's tables have no row for {asked_name} (they have {', '.join(sized)}), so I will not give another model's figure for it."
            ambiguous = sorted({r["row_label"] for r in rows for n in range(1, 4) if (p := " ".join(key(r.get("row_label", "")).split()[:n])) and len(p) > 2
                                and f" {p} " in asked and not _other_version(p, key(r.get("row_label", ""))) and not condition_only(r) and any(f" {key(h)} " in asked for h in r.get("headers") or [] if key(h) and not _GENERIC_HEADER.match(key(h)))})
            asked_conditions = _conditions_named(question)
            if asked_conditions and len(ambiguous) > 1 and not any(f" {key(a)} " in asked for a in ambiguous):  # "GPT-3 with chain of thought": the rows of other conditions are not candidates (29 Dec 2026)
                def own_condition(label):
                    tagged = _ROW_TAG.match(label)
                    return {"chain of thought": "CoT", "standard": "standard", "+ ext. calc": "+ ext. calc"}[tagged.group("tag")] if tagged else None

                ambiguous = [a for a in ambiguous if own_condition(a) in (None, *asked_conditions)] or ambiguous
                models = {re.sub(r"\s+[-–]$", "", _ROW_TAG.sub(lambda m: m.group("base"), a)).strip() for a in ambiguous}
                if len(models) == 1:
                    model = next(iter(models))
                    family = max((" ".join(key(model).split()[:n]) for n in range(1, len(key(model).split()) + 1) if f" {' '.join(key(model).split()[:n])} " in asked), key=len, default="")
                    if family:
                        rewritten = re.sub(r"[\s-]?".join(re.escape(c) for c in family.replace(" ", "")), model, question, count=1, flags=re.IGNORECASE)
                        if rewritten != question:
                            return RuleBasedTutor._table_value_answer(paper, rewritten)
            if len(ambiguous) > 1 and not any(f" {key(a)} " in asked for a in ambiguous):
                return f"The paper's tables have several rows that match: {', '.join(ambiguous)}. Which one do you mean?"
            return ""
        entries = {(row["row_label"], header): (row, header, value) for _, row, header, value in sorted(found, key=lambda item: item[0])}
        if comparing:
            tables: dict = {}
            for row, header, value in entries.values():
                tables.setdefault(row.get("table"), []).append((row, header, value))

            def sides(listed):
                """The models one table's entries compare: its row labels, or its column headers when the table gives a benchmark per row (Table 3 of Mixtral) (28 Dec 2026)."""
                labels, headers = {re.sub(r"\s*\([^)]*\)", "", r["row_label"]) for r, _, _ in listed}, {h for _, h, _ in listed}
                return headers if len(labels) == 1 and len(headers) > 1 else labels

            chosen = max(tables.values(), key=lambda listed: len(sides(listed)))  # the table that holds the most of the models named, not merely the first (28 Dec 2026)
            benchmark = asked.rsplit(" on ", 1)[-1]

            def model_of(row, header):
                """The model of a figure: the row's label, or the column's header when the table gives a benchmark per row and the question names that benchmark."""
                label = key(re.sub(r"\s*\([^)]*\)", "", row["row_label"]))
                return key(header) if label and f" {benchmark.strip()} ".startswith(f" {label} ") else key(row["row_label"])

            if len(sides(chosen)) < 2 and len({model_of(row, header) for listed in tables.values() for row, header, _ in listed}) >= 2:  # each model in a table of its own: their settings may differ, so no comparison (29 Dec 2026)
                told = []
                for table, listed in sorted(tables.items(), key=lambda item: str(item[0])):
                    row, header, value = listed[0]
                    _cite(row["passage_id"], row["sentence"], row.get("page_number"), row.get("section", ""), table=row.get("table"))
                    told.append(f"Table {table} (page {row.get('page_number')}), row {_plain(row['row_label'])}, column {_plain(header)}: {value}")
                return "; ".join(told) + ". No single table gives all the models you named, and different tables can use different evaluation settings, so I do not compare them."
            if len(sides(chosen)) < 2:
                row, header, value = chosen[0]
                _cite(row["passage_id"], row["sentence"], row.get("page_number"), row.get("section", ""), table=row.get("table"))
                return (f"Only {_plain(row['row_label'])} has a {_plain(header)} figure among the models you named ({value}, Table {row.get('table')}, page {row.get('page_number')}); "
                        "no table of the paper gives the other one, so I cannot compare them.")
            listed = chosen
            paired = [(row, header, (row.get("values") or {}).get(header) or []) for row, header, _ in listed]
            if all(pairs for _, _, pairs in paired):  # "17.9 56.9" under "standard / CoT": compared condition by condition, or in the one condition asked (28 Dec 2026)
                common = [c for c, _ in paired[0][2] if all(c in dict(pairs) for _, _, pairs in paired)]
                asked_for = [c for c in common if _qualifier_words(c) & wanted]
                sentences = []
                for condition in asked_for or common:
                    figures = [(float(dict(pairs)[condition]), row, header) for row, header, pairs in paired]
                    top = max(figures, key=lambda item: item[0])
                    tied = sum(item[0] == top[0] for item in figures) > 1
                    gap = f" by {_shown_figure(abs(figures[0][0] - figures[1][0]))} points" if len(figures) == 2 and not tied and _TABLE_DIFFERENCE.search(question) else ""
                    sentences.append("; ".join(f"{_plain(row['row_label'])}, {_plain(header)} ({condition}): {dict(pairs)[condition]} (Table {row.get('table')}, page {row.get('page_number')})"
                                               for row, header, pairs in paired) + f". {'They are tied' if tied else _plain(top[1]['row_label']) + ' is higher'}{gap}{'' if asked_for else ' with ' + condition}.")
                for row, _, _ in paired:
                    _cite(row["passage_id"], row["sentence"], row.get("page_number"), row.get("section", ""), table=row.get("table"))
                return " ".join(sentences)
            numbers = [(_cell_number(value), row, header, value) for row, header, value in listed]
            if len(numbers) >= 2 and all(number is not None for number, *_ in numbers):
                for _, row, _, _ in numbers:
                    _cite(row["passage_id"], row["sentence"], row.get("page_number"), row.get("section", ""), table=row.get("table"))
                best = max(numbers, key=lambda item: item[0])
                parts = "; ".join(f"{_plain(row['row_label'])}, {_plain(header)}: {value} (Table {row.get('table')}, page {row.get('page_number')})" for _, row, header, value in numbers)
                top = _plain(best[1]["row_label"] if len({r["row_label"] for _, r, _, _ in numbers}) > 1 else best[2])
                tied = sum(item[0] == best[0] for item in numbers) > 1
                sides_named = [_plain(r["row_label"]) if len({r2["row_label"] for _, r2, _, _ in numbers}) > 1 else _plain(h) for _, r, h, _ in numbers]
                lead = _verdict_told(question, numbers, sides_named, spoken, key)  # "Does Mixtral beat LLaMA 2 70B on MMLU?": Yes or No first (29 Dec 2026)
                if _TABLE_DIFFERENCE.search(question) and len(numbers) == 2:  # "How many points higher is Mixtral than Mistral 7B on MMLU?": the two figures and what separates them (29 Dec 2026)
                    return f"{lead}{parts}. {_difference_told(numbers, top, tied)}"
                return f"{lead}{parts}. {'They are tied.' if tied else f'{top} is higher.'}"
        _, row, header, value = found[0] if wanted else min(found, key=lambda item: item[0])
        label = row["row_label"] if re.search(r"\((?:standard|chain of thought|\+ ext\. calc)\)$", row["row_label"]) else re.sub(r"\s*\([^)]*\)", "", row["row_label"]).strip()
        _cite(row["passage_id"], row["sentence"], row.get("page_number"), row.get("section", ""), table=row.get("table"))
        column = re.sub(r"\s*\((?!standard\)|CoT\))[^)]*\)", "", header).strip()
        pairs = (row.get("values") or {}).get(header)
        if pairs and wanted and [p for p in pairs if _qualifier_words(p[0]) & wanted]:  # "with chain of thought": only the CoT value of a standard / CoT cell (28 Dec 2026)
            pairs = [p for p in pairs if _qualifier_words(p[0]) & wanted]
        if pairs:  # a cell with one value per sub-column ("standard CoT"): each value with its condition, never the two run together (27 Dec 2026)
            value = " and ".join(f"{number} ({condition})" for condition, number in pairs)
        elif len(str(value).split()) > 1 and _cell_number(value) is None:
            value = f"{len(str(value).split())} values, {', '.join(str(value).split())}, whose sub-columns the table extraction could not identify"
        setting = f" ({setting_note})" if setting_note else ""
        return f"{value}: Table {row.get('table')} (page {row.get('page_number')}), row {label}, column {column}{setting}. The row reads: “{row['sentence']}”"

    @staticmethod
    def _table_superlative_answer(paper, question, superlative, asked, key):
        """The model a results table puts first (or last) on the benchmark the question names, from the verified rows of the table that reports the most models on it; with
        "benefits most from <condition>", the largest change from the standard figure to that condition's. Figures of different settings (standard, chain of thought, ...) are
        never ranked together: a setting the question names is ranked, else each setting on its own. Ties name every tied model. '' when no table has the benchmark."""
        from backend.evidence import table_row_passages, verify_table_row

        every = [r for r in table_row_passages(paper) if verify_table_row(paper, r)]
        settings = {"cot": "CoT", "standard": "standard", "extcalc": "+ ext. calc"}
        asked_settings = [settings[w] for w in _qualifier_words(question) if w in settings]
        by_table: dict = {}
        unread: dict = {}  # (table, benchmark) -> the names whose cell holds figures that are not one number: a ranking says that it leaves them out
        for row in every:
            cells, headers = row.get("cells") or [], row.get("headers") or []
            values = cells[1:] if len(cells) == len(headers) + 1 else cells if len(cells) == len(headers) else []
            own = re.search(r"\((standard|chain of thought|\+ ext\. calc)\)$", row.get("row_label") or "")
            model = re.sub(r"\s+[-–]$", "", re.sub(r"\s*\((?:standard|chain of thought|\+ ext\. calc)\)$", "", row.get("row_label") or "").strip())  # "Codex -": no size printed
            for header, value in zip(headers, values):
                column = re.sub(r"\s*\([^)]*\)$", "", header).strip()
                if not key(column) or f" {key(column)} " not in asked or _GENERIC_HEADER.match(key(column)):
                    continue
                pairs = (row.get("values") or {}).get(header) or []
                found = [(c, float(n), str(n)) for c, n in pairs if _cell_number(n) is not None] if pairs else []
                in_header = re.search(r"\((standard|CoT)\)$", header)  # "SingleOp (standard)", "SingleOp (CoT)": one column per setting
                if not pairs and _cell_number(value) is not None:
                    setting = in_header.group(1) if in_header else ({"chain of thought": "CoT"}.get(own.group(1), own.group(1)) if own else "")
                    found = [(setting, float(_cell_number(value) or 0), str(value).strip())]
                if not found and re.search(r"\d", str(value)):
                    unread.setdefault((row.get("table"), column), []).append(model)
                for setting, number, shown in found:
                    by_table.setdefault((row.get("table"), column), {}).setdefault(model, {})[setting] = (number, row, shown)
        def label_of(row):
            return key(re.sub(r"\s*\([^)]*\)$", "", row.get("row_label") or ""))

        for table in {t for t, _ in by_table}:  # a table of settings ("Hyper-parameters") ranks a model only when the question names one of its rows: "best on WHAS" is about the results table, not the dropout row of the settings (27 Dec 2026)
            mine = [r for r in every if r.get("table") == table]
            if mine and _SETTINGS_CAPTION.search(str(mine[0].get("sentence") or "")[:160]) and _holds_settings(mine) and not any(label_of(r) and f" {label_of(r)} " in asked for r in mine):
                by_table = {k: v for k, v in by_table.items() if k[0] != table}
        if not by_table and not superlative.group("most"):  # a table with a benchmark per row and a model per column (a "WHAS" row, "RSF" and "DeepSurv" columns): the models are the headers (26 Dec 2026)
            for row in every:
                label = re.sub(r"\s*\([^)]*\)$", "", row.get("row_label") or "").strip()
                cells, headers = row.get("cells") or [], row.get("headers") or []
                if not key(label) or f" {key(label)} " not in asked or len(cells) not in (len(headers), len(headers) + 1) or _GENERIC_HEADER.match(key(label)):
                    continue
                for header, value in zip(headers[1:] if len(cells) == len(headers) else headers, cells[1:]):
                    if not key(header) or _GENERIC_HEADER.match(key(header)):
                        continue
                    if _cell_number(value) is None and re.search(r"\d", str(value)):
                        unread.setdefault((row.get("table"), label), []).append(header)
                    elif _cell_number(value) is not None:
                        by_table.setdefault((row.get("table"), label), {}).setdefault(header, {})[""] = (float(_cell_number(value) or 0), row, str(value).strip())
        if not by_table:
            if superlative.group("most") and asked_settings:  # "Which model benefits most from chain of thought?": the answer differs by benchmark, so ask which (26 Dec 2026)
                benchmarks = sorted({re.sub(r"\s*\([^)]*\)$", "", h).strip() for r in every for h, pairs in (r.get("values") or {}).items()
                                if {"standard", "CoT"} <= {c for c, _ in pairs} and key(h) and not _GENERIC_HEADER.match(key(h)) and not re.search(r"[(:]|\s\d+$", h)})
                if benchmarks:
                    return f"The answer differs by benchmark, so name one: the paper's tables compare standard prompting with chain of thought on {', '.join(benchmarks)}. For example: \"Which model benefits most from chain of thought on {benchmarks[0]}?\""
            return ""
        if asked_settings:  # "with an external calculator": the tables that report that setting, not only the table with the most models (29 Dec 2026)
            reporting = {k: v for k, v in by_table.items() if sum(any(setting in asked_settings for setting in values) for values in v.values()) >= 2}
            by_table = reporting or by_table
        (table, column), models = max(by_table.items(), key=lambda item: len(item[1]))
        if len(models) < 2:
            return ""
        page = next(iter(next(iter(models.values())).values()))[1].get("page_number")
        if superlative.group("most"):
            target = (asked_settings or [""])[0]
            changes = {m: v[target][0] - v["standard"][0] for m, v in models.items() if target in v and "standard" in v and target != "standard"}
            if not changes:
                return (f"Table {table} does not give each model's {_plain(column)} both with and without {target or 'the condition you named'}, "
                        "so it does not show which model benefits most.")
            pick = max if superlative.group("most").lower() == "most" else min
            top = pick(changes.values())
            winners = sorted(m for m, c in changes.items() if c == top)
            for m in winners:
                row = models[m][target][1]
                _cite(row["passage_id"], row["sentence"], row.get("page_number"), row.get("section", ""), table=row.get("table"))
            places = 1
            told = "; ".join(f"{_plain(m)} from {models[m]['standard'][2]} to {models[m][target][2]} ({changes[m]:+.{places}f})" for m in winners)
            who = " and ".join(_plain(m) for m in winners)
            verb = "gain" if top > 0 else "change"
            return f"{who} {'benefit' if len(winners) > 1 else 'benefits'} {superlative.group('most').lower()} from {target} on {_plain(column)} in Table {table} (page {page}): {told}, the {'largest' if pick is max else 'smallest'} {verb} among the {len(changes)} models it lists."
        pick = max if superlative.group("best") else min
        sample = next(iter(next(iter(models.values())).values()))[1].get("sentence") or ""
        flipped = False
        if not re.search(r"\b(?:highest|lowest)\b", question, re.IGNORECASE) and _lower_is_better(column, sample):
            pick, flipped = (min if pick is max else max), True  # "best" on an error, loss or "lower is better" column is the smallest figure (26 Dec 2026)
        groups: dict = {}
        for m, values in models.items():
            for setting, (number, row, shown) in values.items():
                if not asked_settings or setting in asked_settings:
                    groups.setdefault(setting, []).append((number, m, row, shown))
        ranked = {m for listed in groups.values() for _, m, _, _ in listed}
        left_out = [name for name in dict.fromkeys(unread.get((table, column), [])) if name not in ranked]  # a model with a readable figure in another of its rows is ranked by that one
        if not groups:
            return f"Table {table} gives no {_plain(column)} figure under {', '.join(asked_settings)}, so I cannot say which model is {'best' if pick is max else 'lowest'} there."
        sentences = []
        for setting, listed in sorted(groups.items()):
            top = pick(number for number, _, _, _ in listed)
            winners = sorted(((m, row) for number, m, row, _ in listed if number == top), key=lambda item: item[0])
            shown = next(text for number, _, _, text in listed if number == top)
            for _, row in winners:
                _cite(row["passage_id"], row["sentence"], row.get("page_number"), row.get("section", ""), table=row.get("table"))
            who = " and ".join(_plain(m) for m, _ in winners)
            where = f" with {setting}" if setting else ""
            sentences.append(f"{who} {'are tied' if len(winners) > 1 else 'is'} {'highest' if pick is max else 'lowest'}{(' (' + ('best' if superlative.group('best') else 'worst') + ', as lower is better here)') if flipped else ''} on {_plain(column)}{where} in Table {table} (page {page}), "
                             f"at {shown}, among the {len(listed)} {'entries I could read' if left_out else 'models it lists'}.")
        if left_out:
            names = ", ".join(_plain(name) for name in left_out)
            sentences.append(f"Not ranked, because the cell is not a single number: {names}. Check the table before relying on this order.")
        return " ".join(sentences)

    @staticmethod
    def _table_condition_comparison(found, conditions, question):
        """Which of two prompting conditions gives the higher figure for one model on one benchmark, with both figures, their gap and both cells cited: "Is chain of thought better than standard
        for PaLM 540B on GSM8K?" -> "Yes. ... CoT 56.9 versus standard 17.9 ...: CoT is higher by 39.0 (+39.0)". A tie says so. The model's table giving only one of the two conditions says that it
        cannot compare them (29 Dec 2026)."""
        first, second = conditions[0], conditions[1]
        spoken = {"CoT": "chain of thought (CoT)", "standard": "standard prompting", "+ ext. calc": "an external calculator"}
        cells, paired = _condition_cells(found)
        for (table, base, column), values in sorted(cells.items(), key=lambda item: item[0] not in paired):
            if first not in values or second not in values:
                continue
            (a, row_a), (b, row_b) = values[first], values[second]
            for row in {id(r): r for r in (row_a, row_b)}.values():
                _cite(row["passage_id"], row["sentence"], row.get("page_number"), row.get("section", ""), table=row.get("table"))
            pages = ", ".join(sorted({str(r.get("page_number")) for r in (row_a, row_b)}))
            places = max(len(str(n).split(".")[1]) if "." in str(n) else 0 for n in (a, b))
            gap = float(a) - float(b)
            model = re.sub(r"\s+[-–]$", "", base)  # "Codex -": no size printed
            where = f"for {_plain(model)}'s {_plain(column)} (Table {table}, page {pages})"
            if gap == 0:
                return f"{'No, they are tied. ' if _YES_NO.match(question) else ''}{first} and {second} are tied at {a} {where}."
            holds = gap < 0 if _LOWER_WORDS.search(question) else gap > 0
            lead = ("Yes. " if holds else "No. ") if _YES_NO.match(question) else ""
            top, other = (first, second) if gap > 0 else (second, first)
            return f"{lead}{first} {a} versus {second} {b} {where}: {top} is higher by {abs(gap):.{places}f} (+{abs(gap):.{places}f})."
        row, header = found[0][1], found[0][2]
        model, column = re.sub(r"\s*\([^)]*\)$", "", row["row_label"]), re.sub(r"\s*\([^)]*\)$", "", header)
        return (f"The paper's tables do not give {_plain(model)}'s {_plain(column)} under both {spoken[first]} and {spoken[second]}, so I cannot compare the two conditions.")

    @staticmethod
    def _table_delta_answer(found, wanted, question=""):
        """The change a prompting condition makes to one model's figure on one benchmark, from a cell that gives the figure under both conditions ("GSM8K (standard / CoT): 17.9 56.9")
        or from the model's condition rows ("PaLM 540B (standard)", "PaLM 540B (chain of thought)"); both cells are cited. Without both figures in one table the answer says so."""
        cells, paired = _condition_cells(found)
        for (table, base_model, column), conditions in sorted(cells.items(), key=lambda item: item[0] not in paired):
            if len(conditions) < 2:
                continue
            named_conditions = _conditions_named(question)
            if named_conditions:  # "How much does an external calculator add to chain of thought?": the change to the first condition named, from the second (29 Dec 2026)
                target = named_conditions[0]
                if len(named_conditions) > 1:
                    base = named_conditions[1]
                elif (explicit := _baseline_named(question)) is not None:
                    base = explicit
                else:  # an external calculator is added to chain of thought; chain of thought is measured from standard prompting
                    base = "CoT" if target == "+ ext. calc" and "CoT" in conditions else "standard"
                if target == base or target not in conditions or base not in conditions:
                    continue
                (before, first), (after, second) = conditions[base], conditions[target]
                targets = [target]
            else:
                targets = [c for c in conditions if _qualifier_words(c) & wanted and c != "standard"] if wanted else [c for c in conditions if c != "standard"]
                base = "standard"
                if len(targets) != 1 or "standard" not in conditions:
                    continue
                (before, first), (after, second) = conditions["standard"], conditions[targets[0]]
            places = max(len(str(n).split(".")[1]) if "." in str(n) else 0 for n in (before, after))
            change = float(after) - float(before)
            for row in {id(r): r for r in (first, second)}.values():
                _cite(row["passage_id"], row["sentence"], row.get("page_number"), row.get("section", ""), table=row.get("table"))
            pages = sorted({str(r.get("page_number")) for r in (first, second)})
            way = "raises" if change > 0 else "lowers" if change < 0 else "leaves unchanged"
            named = {"CoT": "Chain of thought", "+ ext. calc": "An external calculator", "standard": "Standard prompting"}.get(targets[0], targets[0])
            model = re.sub(r"\s+[-–]$", "", base_model)
            return (f"{named} {way} {_plain(model)}'s {_plain(column)} from {before} ({base}) to {after} ({targets[0]}): {change:+.{places}f} "
                    f"(Table {table}, page {', '.join(pages)}).")
        row, header = found[0][1], found[0][2]
        model, column = re.sub(r"\s*\([^)]*\)$", "", row["row_label"]), re.sub(r"\s*\([^)]*\)$", "", header)
        return f"The paper's tables give {_plain(model)}'s {_plain(column)} under one condition only, so they do not show how much a condition changes it."

    @staticmethod
    def _author_ordinal_answer(paper, match, cite):
        """The first, second, ..., last or first N authors, read from the PDF's metadata list in its order (26 Dec 2026); never guessed from the text."""
        metadata = getattr(paper, "metadata", None)
        listed = [name.strip() for name in re.split(r",\s*(?:and\s+)?|;\s*|\s+and\s+", (getattr(metadata, "author", "") or "").strip()) if name.strip()]
        if not listed:
            return "The PDF's metadata lists no authors, and I do not guess them from the text."
        cite("metadata~authors", ", ".join(listed), None, "PDF metadata")
        count = len(listed)
        names = f"{count} author{'s' if count != 1 else ''}"
        if match.group("many"):
            wanted = _AUTHOR_COUNT_WORDS.get(match.group("many").lower()) or int(match.group("many"))
            if wanted > count:
                return f"The PDF's metadata lists only {names}: {', '.join(listed)}."
            return f"The first {wanted} authors (as listed in the PDF's metadata) are {', '.join(listed[:wanted])}."
        word = match.group("which").lower()
        position = count if word == "last" else _AUTHOR_ORDINALS.get(word) or int("".join(ch for ch in word if ch.isdigit()) or 0)
        if position > count:
            return f"The PDF's metadata lists only {names}, so there is no {word} author."
        return f"The {word} author (as listed in the PDF's metadata, {position} of {count}) is {listed[position - 1]}."

    @staticmethod
    def _citation_answer(paper, question):
        """Questions the bibliography and the paper's metadata answer: 'Which paper introduced PPO?' / 'Who proposed the Bradley-Terry model?' (the work cited beside the name in the paper's own sentence, resolved to its
        parsed reference), 'What is reference 46?' and 'Who are the authors of this paper?' (the PDF's metadata). A marker whose number the bibliography lacks is reported as unresolved; nothing is invented."""
        from backend import reading_list

        text = question.strip()
        number = _REFERENCE_NUMBER.search(text) or _BRACKET_QUESTION.match(text)
        if number:
            n = int(number.group(1))
            described = reading_list.describe_reference(paper, n)
            if described:
                _cite(f"reference~{n}", described, None, "References", reference=n)
            return f"Reference [{n}] is {described}." if described else f"This paper's parsed bibliography has no reference [{n}]."
        ordinal = _AUTHOR_ORDINAL_QUESTION.search(text)
        if ordinal:
            return RuleBasedTutor._author_ordinal_answer(paper, ordinal, _cite)
        if _AUTHORS_QUESTION.search(text):
            metadata = getattr(paper, "metadata", None)
            authors = (getattr(metadata, "author", "") or "").strip()
            title = (getattr(metadata, "title", "") or "").strip()
            if not authors:
                return "The PDF's metadata lists no authors, and I do not guess them from the text."
            _cite("metadata~authors", authors, None, "PDF metadata")
            return f"{'“' + title + '” is by ' if title else 'The paper is by '}{authors} (as listed in the PDF's metadata)."
        match = _INTRODUCED_QUESTION.match(text)
        if not match:
            return ""
        subject = re.sub(r"^(?:the|a|an)\s+", "", match.group("subject").strip(" ?.!\"'"), flags=re.IGNORECASE)
        if not subject or len(subject) > 60:
            return ""
        found = reading_list.who_introduced(paper, subject)
        if found is None:
            return ""
        sentence, page, numbers = found
        listed = reading_list.resolve_markers(paper, [" ".join(f"[{n}]" for n in numbers)])
        from backend.evidence import passage_id as _passage_id

        _cite(_passage_id("", sentence), sentence, page, "")
        for n in numbers:
            described = reading_list.describe_reference(paper, n)
            if described:
                _cite(f"reference~{n}", described, None, "References", reference=n)
        return f"The paper cites {listed} for {subject}: “{' '.join(sentence.split())}”" + (f" (page {page})." if page else ".")

    @staticmethod
    def _is_the_papers_subject(paper, name):
        """Whether `name` is the paper itself or its own method: the paper/work/approach/method, a word of its title, or the initials of its title ('DPO' for 'Direct Preference Optimization')."""
        name = name.strip().lower()
        if name in {"paper", "work", "approach", "method", "model", "study", "it", "this paper", "the paper"}:
            return True
        title = str(getattr(getattr(paper, "metadata", None), "title", "") or "")
        head = re.split(r"[:\u2014-]\s", title)[0]
        initials = "".join(w[0] for w in re.findall(r"[A-Za-z]+", head) if w.lower() not in {"of", "the", "a", "for", "and"}).lower()
        return bool(name) and (name in title.lower() or name == initials)

    @staticmethod
    def _numbered_answer(paper, question):
        """'What does Figure 2 show?', 'Explain Table 3', 'What is in section 5.2?': that very part of the paper, quoted and recorded as evidence, or that the paper has no such number (see numbered_elements.py)."""
        from backend.evidence import passage_id as _passage_id

        from .numbered_elements import look_up

        blocks = []
        for found in look_up(paper, question):
            lines = [found.note]
            for number, passage in enumerate(found.passages, start=1):
                page = f", page {passage['page_number']}" if passage["page_number"] else ""
                lines.append(f"{number}. From {passage['section'] if passage['section'].startswith('caption of') else 'section ' + chr(34) + passage['section'] + chr(34)}{page}: \u201c{passage['sentence']}\u201d")
                _cite(_passage_id(passage["section"], passage["sentence"]), passage["sentence"], passage["page_number"], passage["section"])
            blocks.append("\n".join(lines))
        return "\n\n".join(blocks)

    @staticmethod
    def _section_answer(paper, question):
        """A question about a named section ('Summarize the discussion section', 'What does the conclusion say?') or about what the paper admits it cannot do ('What are the limitations of DPO?'): the paper's own sentences of that section, or of
        the paragraph that opens with the limitations, quoted with section and page and recorded as evidence. A named section the paper does not have, or a limitations question the paper never answers, says so instead of falling back to a
        concept definition (21 Dec 2026)."""
        from backend.sentences import split_sentences

        numbered = RuleBasedTutor._numbered_answer(paper, question)
        if numbered:
            return numbered
        paragraphs = [p for p in getattr(paper, "paragraphs", None) or [] if str(getattr(p, "content", "")).strip()]
        text = " ".join(question.lower().split())
        if not paragraphs:
            return ""

        def quoted(rows):
            from backend.evidence import passage_id as _passage_id

            passages = []
            for paragraph, sentences in rows:
                for sentence in sentences:
                    sentence = " ".join(sentence.split())
                    passages.append({"section": paragraph.section_title, "page_number": paragraph.page_number, "sentence": sentence})
                    _cite(_passage_id(paragraph.section_title, sentence), sentence, paragraph.page_number, paragraph.section_title)
            return RuleBasedTutor._grounded_quotations(passages) if passages else ""

        named = _SECTION_QUESTION.search(text) or _SECTION_EVERYDAY.search(text) or _PAPER_SUMMARY.search(text)
        if named:
            groups = named.groupdict()
            called = "abstract" if "summary" in groups else re.sub(r"\s+", " ", groups.get("name") or groups.get("name_b") or groups.get("name_c") or "conclusion")  # the paper's own summary of what it does is its abstract (26 Dec 2026)
            wanted = _SECTION_ALIASES.get(called, called)
            titles = list(dict.fromkeys(p.section_title for p in paragraphs))
            matching = [t for t in titles if wanted in re.sub(r"^[\d.\sA-Z]{1,4}(?=\s)", "", t).lower() or wanted in t.lower()]
            note = ""
            if not matching and "summary" in groups:  # a document with no abstract (a notebook): what it is about is how it opens, its title and first text (26 Dec 2026)
                first_text: list[Any] = []
                from backend.evidence import figure_text as _figure_text

                for paragraph in paragraphs:
                    if first_text or _tabular(paragraph.content):
                        continue
                    body = re.sub(r"^(?:Open In Colab\s*)?(?:No description has been provided for this image\s*)?", "", " ".join(paragraph.content.split()))  # a notebook export's button and empty image text
                    prose = [sentence for sentence in split_sentences(body) if not _figure_text(sentence) and len(sentence.split()) >= 6]
                    if prose:
                        first_text.append((paragraph, prose[:2]))
                opened = quoted(first_text)
                return "This document has no abstract; this is how it opens. " + opened if opened else opened
            if not matching and wanted == "conclusion":  # no section called Conclusion: the paper's last numbered section that discusses or sums up its work closes it instead (DPO's "7 Discussion")
                closing = [t for t in titles if re.match(r"^\d+\s", t) and re.search(r"\b(?:discussion|summary|concluding)\b", t, re.IGNORECASE)]
                if closing:
                    matching = closing[-1:]
                    note = f"This paper has no section called Conclusion; its closing section is \u201c{closing[-1]}\u201d. "
            if not matching:
                main = [t for t in titles if not re.match(r"^\d+\.\d", t) and t != "Front Matter"][:12]
                return f"This paper has no section I can match to \u201c{called}\u201d, so I will not guess. Its main sections are: {'; '.join(main)}."
            rows: list[Any] = []
            from backend.evidence import figure_text

            for paragraph in paragraphs:
                if paragraph.section_title == matching[0] and len(rows) < 3 and not _tabular(paragraph.content):  # a table set inside the section is not its prose
                    prose = [sentence for sentence in split_sentences(" ".join(paragraph.content.split())) if not figure_text(sentence) and not re.match(r"^[\u2217*\u2020\u2021\u00a7\u00b6]", sentence.strip()) and len(sentence.split()) >= 5]  # nor are its captions and figure labels, or the footnotes set beside an abstract ("\u2217Equal contribution.")
                    if prose:
                        rows.append((paragraph, prose[:2]))
            found = quoted(rows)
            return note + found if found else found
        if _LIMITATIONS_QUESTION.search(text):
            subject = re.search(r"\b(?:limitations?|weaknesses|shortcomings|drawbacks)\s+(?:of|in|with)\s+(?:the\s+|this\s+|our\s+)?(?P<x>[a-z0-9\- ]+?)\s*\??$", text)
            if subject and not RuleBasedTutor._is_the_papers_subject(paper, subject.group("x")):
                return ""  # the limitations of another method ("of RLHF") are not what this paper says about itself
            for paragraph in paragraphs:
                body = " ".join(paragraph.content.split())
                opening = _LIMITATIONS_OPENING.match(body)
                if opening or re.search(r"\blimitations?\b", paragraph.section_title, re.IGNORECASE):
                    return quoted([(paragraph, split_sentences(body)[:3])])
            return "I could not find a limitations passage in this paper, so I will not guess."
        return ""

    @staticmethod
    def _symbol_answer(paper, question):
        """'What does pi_ref stand for?', 'What does sigma denote?', 'What is \u03b2?': the sentence in which the paper itself introduces the symbol (its symbol glossary first, else the first sentence that names the symbol with a defining cue such as
        'where', 'denotes', 'namely'), quoted with its section and page. Only a Greek letter (or its spelled name), a subscripted form (pi_ref) or the word 'symbol' makes a question a symbol question; an ordinary word never does. A symbol the
        paper never introduces is said to be unresolved (21 Dec 2026)."""
        from backend.evidence import passage_id as _passage_id
        from backend.sentences import split_sentences

        match = _SYMBOL_QUESTION.match(question.strip())
        raw = (match.group("sym") or match.group("sym2")) if match else ""
        if not raw:
            return ""
        raw = raw.strip("`$\\\"'(),.")
        base, _, sub = raw.partition("_")
        letter = _GREEK.get(base.lower())
        spelled = bool(re.search(r"\bsymbol\b", question, re.IGNORECASE))
        if not (letter or (spelled and raw.isascii() and len(raw) <= 12) or any(ord(c) > 127 for c in raw)):
            return ""
        symbol = (letter or base) + sub.replace("_", "")
        shown = f"{symbol}"
        for entry in getattr(paper, "symbol_glossary", None) or []:
            if entry.get("symbol") == symbol:
                _cite(_passage_id(entry.get("section") or "", entry["sentence"]), entry["sentence"], entry.get("page_number"), entry.get("section") or "")
                return f"In this paper {shown} is {entry['meaning']} (section {entry.get('section') or 'unknown'}, page {entry.get('page_number') or 'unknown'}): \u201c{' '.join(entry['sentence'].split())}\u201d"
        pattern = re.compile(rf"(?<![A-Za-z\u0370-\u03ff]){re.escape(symbol)}(?![A-Za-z0-9\u0370-\u03ff]|\()" if not sub else rf"(?<![A-Za-z\u0370-\u03ff]){re.escape(symbol)}(?![A-Za-z])")
        for paragraph in getattr(paper, "paragraphs", None) or []:
            if str(paragraph.section_title).lower() in ("front matter", "references"):
                continue
            for sentence in split_sentences(" ".join(str(paragraph.content).split())):
                if pattern.search(sentence) and _DEFINING_CUE.search(sentence):
                    _cite(_passage_id(paragraph.section_title, sentence), sentence, paragraph.page_number, paragraph.section_title)
                    page = f", page {paragraph.page_number}" if paragraph.page_number else ""
                    return f"The paper introduces {shown} in section {paragraph.section_title}{page}: \u201c{sentence}\u201d"
        return f"I could not find where this paper introduces {shown}, so I will not guess its meaning."

    @staticmethod
    def _equation_answer(paper, question):
        """'What does equation 7 say?', 'Eq. (7)', 'Show me Eq. 7' -> the paper's equation with that number; 'What is the DPO loss?' -> the equation whose left-hand side (or introducing sentence) names the method.
        The answer gives the rendered expression, its page and section, the sentence that introduces it (one that cites it by number, else the one that leads into it) and the paper's own meaning of its
        symbols, all from the paper's equation links; an equation whose extraction looks garbled carries the warning the analysis gives. A question that names neither a number nor a method's loss or objective, and every
        "What is X?" definition, is left to the other answers ('' here)."""
        equations = [item for item in getattr(paper, "equations", None) or [] if str(getattr(item, "expression", "")).strip()]
        if not equations:
            return ""
        nth = _NTH_EQUATION.search(question)
        if nth:  # "What is the second equation?": the paper's equation 2 when it numbers its equations, else the second in reading order (27 Dec 2026)
            word = nth.group("nth").lower()
            place = len(equations) if word == "last" else _AUTHOR_ORDINALS.get(word) or int("".join(ch for ch in word if ch.isdigit()) or 0)
            if word != "last" and any(getattr(item, "tag", "") for item in equations):
                numbered = [item for item in equations if str(getattr(item, "tag", "") or "") == str(place)]
                return RuleBasedTutor._describe_equation(paper, numbered[0], also=numbered[1:]) if numbered else f"I did not extract an equation numbered {place} from this paper."
            if 1 <= place <= len(equations):
                return RuleBasedTutor._describe_equation(paper, equations[place - 1])
            return f"I extracted only {len(equations)} equation{'s' if len(equations) != 1 else ''} from this paper, so there is no {word} one."
        number = _EQUATION_NUMBER.search(question)
        if number:
            wanted = number.group(1)
            found = [item for item in equations if str(getattr(item, "tag", "") or "") == wanted]
            if not found and not any(getattr(item, "tag", "") for item in equations) and 1 <= int(wanted) <= len(equations):
                # the paper numbers none of its equations (Mixtral): say so, and give the one in that place in reading order, which the equation list calls "unnumbered (Nth)" (26 Dec 2026)
                return (f"This paper does not number its equations, so there is no equation {wanted} in it; the {_ordinal(int(wanted))} equation I extracted (in reading order) is below.\n"
                        + RuleBasedTutor._describe_equation(paper, equations[int(wanted) - 1]))
            if not found:
                tags = sorted({str(getattr(item, "tag", "")) for item in equations if getattr(item, "tag", "")}, key=lambda t: (len(t), t))
                known = (f" Numbered equations I extracted: {', '.join(tags)}." if tags
                         else f" The paper does not number its equations; I extracted {len(equations)}, unnumbered (1st to {_ordinal(len(equations))} in reading order).")
                return f"I did not extract an equation numbered {wanted} from this paper.{known}"
            return RuleBasedTutor._describe_equation(paper, found[0], also=found[1:])
        asked = _OBJECTIVE_QUESTION.match(question)
        if not asked:
            return ""
        question = asked.group("named") or asked.group("method") or ""
        names: list[str] = []
        run: list[str] = []
        for word in [*re.findall(r"[A-Za-z][A-Za-z0-9\-]+", question), ""]:  # the method's name: a run of words that are not question words ("Direct Preference Optimization", "DPO", "Mixtral")
            if word and word.lower() not in _OBJECTIVE_STOP and (len(word) >= 3 or word.isupper()):
                run.append(word)
                continue
            if run:
                names += [" ".join(run), *(["".join(w[0] for w in run).upper()] if len(run) > 1 else [])]  # the spelled-out name and its initials ("DPO"), which is what the paper's own left-hand side uses
            run = []
        if not names:
            return ""
        from backend.parsing import equation_links

        links = equation_links.link(paper)
        scored: list[Any] = []
        for item in equations:
            raw = str(getattr(item, "lhs", "") or item.expression.split("=")[0])
            lhs = re.sub(r"[^a-z0-9]", "", raw.lower())
            lead = " ".join(part["sentence"] for part in [*(links.get(item.equation_id, {}).get("references") or []), links.get(item.equation_id, {}).get("introduction") or {}] if part).lower()
            squashed = [re.sub(r"[^a-z0-9]", "", n.lower()) for n in names]
            named_by_lhs = any(n and n in lhs for n in squashed)
            is_loss = any(lhs.startswith("l" + n) for n in squashed) and "∇" not in raw  # "LDPO(πθ; πref)" is the loss; "∇θLDPO" is its gradient
            mentioned = any(re.search(rf"(?<![a-z0-9]){re.escape(n.lower())}(?![a-z0-9])", lead) for n in names) and bool(_OBJECTIVE_WORD.search(lead))
            score = 4 * is_loss + 2 * named_by_lhs + mentioned
            if score:
                scored.append((-score, 0 if getattr(item, "tag", "") else 1, item.page_number or 10**6, item.equation_id, item))
        scored.sort(key=lambda row: row[:4])
        best = [row[4] for row in scored if row[0] == scored[0][0]] if scored else []
        return RuleBasedTutor._describe_equation(paper, best[0], also=best[1:]) if best else ""

    @staticmethod
    def _describe_equation(paper, equation, also=()):
        from backend.parsing import equation_links
        from backend.parsing.equation_structure import is_reliable

        link = equation_links.link(paper).get(equation.equation_id, {})
        place = next((i for i, item in enumerate(getattr(paper, "equations", None) or [], 1) if item is equation), None)
        label = f"Equation {equation.tag}" if getattr(equation, "tag", "") else (f"Equation (unnumbered ({_ordinal(place)}))" if place else f"Equation (unnumbered, id {equation.equation_id})")  # the list's own label (27 Dec 2026)
        where = ", ".join(part for part in (f"page {equation.page_number}" if equation.page_number else "", f"section {equation.section}" if equation.section else "") if part)
        text = f"{label}{f' ({where})' if where else ''}: {' '.join((getattr(equation, 'rendered', '') or equation.expression).split())}"
        references = sorted(link.get("references") or [], key=lambda item: abs((item.get("page_number") or equation.page_number or 0) - (equation.page_number or 0)))
        lead = link.get("introduction") or (references[0] if references else None)
        _cite(f"equation~{equation.equation_id}", (getattr(equation, "rendered", "") or equation.expression), equation.page_number, equation.section, equation=getattr(equation, "tag", "") or "")
        if lead:
            from backend.evidence import passage_id as _passage_id

            _cite(_passage_id(lead.get("section") or "", lead["sentence"]), lead["sentence"], lead.get("page_number"), lead.get("section") or "")
            text += f"\nThe paper introduces it: “{lead['sentence']}” (page {lead['page_number']})." if lead.get("page_number") else f"\nThe paper introduces it: “{lead['sentence']}”."
        meanings = [f"{item['symbol']}: {item['meaning']}" for item in (link.get("symbols") or [])[:4]]
        if meanings:
            text += "\nThe paper says of its symbols: " + "; ".join(meanings) + "."
        if not is_reliable(equation):
            notes = ", ".join(getattr(equation, "quality_notes", []) or []) or "the text layer reading is unreliable"
            text += f"\nWarning: the extraction of this equation looks garbled ({notes}); check the PDF before relying on it."
        if also:
            text += "\nOther equations that also match: " + ", ".join(f"Equation {item.tag}" if getattr(item, "tag", "") else f"id {item.equation_id}" for item in also[:3]) + "."
        return text

    @staticmethod
    def _study_plan_answer(paper, question):
        """Answer paper-level study questions (what to learn first, how long,
        how hard) from the learning plan, study time and difficulty already computed.
        The time, difficulty, learning-order and readiness branches answer only a study question: one about the learner, the paper as reading
        material, or a planned concept (_asks_about_paper_content); "How long is the context window?" asks about the paper's content and is
        left to paper retrieval."""

        text = _normalise(question)
        content = _asks_about_paper_content(text, paper)

        if not content and re.search(r"\b(how (long|many hours|many days|much time)|time (to|will|does))\b", text):
            estimate = getattr(paper, "study_time", None)
            if estimate is None:
                return ""
            plan = getattr(paper, "learning_plan", [])
            done = RuleBasedTutor._studied(paper)
            if RuleBasedTutor._nothing_detected(paper) and not plan:
                return NO_CONCEPTS_ANSWER
            if not plan and estimate.total_hours == 0:  # nothing was planned (e.g. everything marked known), so nothing was studied either
                return "There are no prerequisites left to study, so no preparation time is left."
            maths_left = [step for step in getattr(paper, "math_steps", None) or [] if step.concept not in done]  # a mathematics step still to study keeps time left (25 Dec 2026)
            if estimate.total_hours == 0 or (plan and all(step.concept in done for step in plan) and not maths_left):
                return "You have studied every planned prerequisite; no preparation time is left."
            hours = sum(step.estimated_hours for step in plan if step.concept not in done) if plan else estimate.total_hours
            if getattr(paper, "adapted_remaining_hours", None) is not None:
                hours = paper.adapted_remaining_hours  # the session view's remaining hours, mathematics steps included (27 Dec 2026)
            days = max(1, estimate.recommended_days)  # the estimate already schedules only the steps that are not studied
            return (
                f"Plan about {hours:g} hours of preparation, roughly "
                f"{int(days)} {'day' if int(days) == 1 else 'days'} at {estimate.average_hours_per_day:g} hours a day."
            )

        if not content and re.search(r"\b(how (hard|difficult)|difficulty)\b", text):
            difficulty = getattr(paper, "difficulty", None)
            if difficulty is None:
                return ""
            return f"Difficulty: {difficulty.level}. {difficulty.explanation}".strip()

        if not content and re.search(
            r"\b(prerequisites?|prereqs?|background|study|learn|know|read first|start with|before reading)\b", text
        ):
            steps = sorted(getattr(paper, "learning_plan", []), key=lambda step: step.order)
            if not steps:
                if getattr(paper, "concepts", None):  # concepts were found but nothing is left to study
                    return "There are no prerequisites left to study for this paper."
                return NO_CONCEPTS_ANSWER if RuleBasedTutor._nothing_detected(paper) else ""
            done = RuleBasedTutor._studied(paper)
            todo = [step for step in steps if step.concept not in done]
            maths = [step for step in getattr(paper, "math_steps", None) or [] if step.concept not in done]  # a studied mathematics step is not listed again (25 Dec 2026)
            if not todo and not maths:
                return "You have studied every planned prerequisite; you are ready to read the paper."
            listed = "; ".join(
                [f"{step.order}. {step.concept} (~{step.estimated_hours} h)" for step in todo]
                + [f"{len(steps) + n}. {step.concept} (~{step.estimated_hours} h)" for n, step in enumerate(maths, 1)]
            )  # the mathematics steps too, which the time answer counts (28 Dec 2026)
            finished = f" Already studied: {', '.join(c for c in (s.concept for s in steps) if c in done)}." if done else ""
            return f"Study these in order before the paper: {listed}.{finished}"

        if re.search(r"\b(equations?|formulas?|formulae)\b", text):
            equations = getattr(paper, "equations", [])
            if not equations:
                return "No equations were extracted from this paper."
            # the paper's own number when it gives one, which is what "equation 7" looks up; else its place in reading order, never the internal id (26 Dec 2026)
            shown = "; ".join(f"({'Equation ' + str(item.tag) if getattr(item, 'tag', '') else f'unnumbered ({_ordinal(position)})'}) {' '.join(item.expression.split())} [{item.section}]"
                              for position, item in enumerate(equations[:5], 1))
            more = f" and {len(equations) - 5} more" if len(equations) > 5 else ""
            return f"The paper has {len(equations)} extracted equation{'s' if len(equations) != 1 else ''}: {shown}{more}."

        if re.search(r"\b(progress|how (much|many)\b.*\b(completed?|done|finished|studied))\b", text):
            readiness = getattr(paper, "readiness", None)
            if readiness is None:
                return ""
            done = [step.concept for step in sorted(getattr(paper, "learning_plan", []), key=lambda step: step.order)
                    if step.concept in RuleBasedTutor._studied(paper)]
            listed = f" Studied: {', '.join(done)}." if done else ""
            return f"You have studied {readiness.completed_concepts} of {readiness.total_concepts} planned prerequisites ({readiness.progress_percent}%).{listed}"

        if re.search(r"\b(concepts|topics)\b", text) and re.search(r"\b(cover|covers|covered|discuss|discusses|mention|mentions|contain|contains|about|main|key|detected|find|found|use|uses|used|include|includes|involve|involves|rely|relies)\b", text):
            concepts = sorted(getattr(paper, "concepts", []), key=lambda item: -item.occurrences)
            if not concepts:
                return ""
            listed = ", ".join(f"{item.name} ({item.occurrences}x)" for item in concepts)
            return f"The paper discusses these concepts, most mentioned first: {listed}."

        if re.search(r"\b(paper|article)\b.*\babout\b|\babout\b.*\b(paper|article)\b", text):  # "what is the paper about?"
            concepts = sorted(getattr(paper, "concepts", []), key=lambda item: -item.occurrences)[:3]
            if not concepts:
                return ""
            title = getattr(getattr(paper, "metadata", None), "title", "") or "This paper"
            return f"{title} is mostly about: {', '.join(item.name for item in concepts)} (the concepts it mentions most)."

        if not content and re.search(r"\b(ready|readiness)\b", text):
            readiness = getattr(paper, "readiness", None)
            if readiness is None:
                return ""
            if RuleBasedTutor._nothing_detected(paper):  # "Ready to Read (100%)" over an empty plan would be a verdict about nothing
                return NO_CONCEPTS_ANSWER
            verdict = "You are ready to read the paper." if readiness.ready_to_read else "You are not ready to read the paper yet."
            return f"{verdict} {readiness.status}: {readiness.completed_concepts} of {readiness.total_concepts} planned concepts ready ({readiness.progress_percent}%)."

        return ""


# The words a study question is made of: who studies (the learner), what is read (the paper as reading material), and the question's own frame. Whatever a time,
# difficulty, order or readiness question names beyond these is its subject; when that subject is not a concept of the learner's plan, the question is about
# something in the paper ("How long is the context window?", "Is the model ready to be deployed?") and goes to paper retrieval, not to the study plan.
_LEARNER = re.compile(r"\b(i|me|my|myself|we|us|our|you|your)\b")
_STUDY_FRAME = frozenset("""
how long many much hours hour days day weeks week minutes time times take takes taking took will would does do did is are am was were be been being it this that these those
to the a an of for in on at with by and or before after first next then hard difficult difficulty easy tough challenging ready readiness prepared prepare preparation
what which should shall can could need needs needed must i me my we us our you your get finish finished complete completed done start begin learn learning learned study
studying studied read reading know knowing understand understanding paper papers article articles everything all prerequisites prerequisite prereqs prereq background
plan planned concepts concept topics topic material enough left remaining still roughly approximately about overall total estimate estimated so far yet now really
""".split())


def _asks_about_paper_content(text, paper):
    """True when a time, difficulty, order or readiness question is about something in the paper rather than about studying it: no learner pronoun, and it names a
    subject other than the paper and its planned concepts (in the normalised text). "How long will it take me?", "How hard is this paper?", "Am I ready?" and "How
    long will attention take?" stay study questions; "How long did training take?" and "How difficult are the GSM8K problems?" do not."""
    if _LEARNER.search(text):
        return False
    planned = {_normalise(name) for name in [*(step.concept for step in getattr(paper, "learning_plan", []) or []),
                                             *(getattr(item, "name", "") for item in getattr(paper, "concepts", []) or [])] if name}
    rest = text
    for name in sorted(planned, key=len, reverse=True):
        rest = re.sub(rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])", " ", rest)
    return any(word not in _STUDY_FRAME for word in re.findall(r"[a-z0-9][a-z0-9\-]*", rest))


_SECTION_ALIASES = {"methods": "method", "methodology": "method", "conclusions": "conclusion", "experiment": "experiments", "limitation": "limitations"}
_SECTION_NAMES = r"abstract|introduction|related\s+work|background|preliminaries|methodology|methods?|experiments?|results|discussion|conclusions?"
_SECTION_QUESTION = re.compile(rf"^(?:please\s+)?(?:summari[sz]e|explain|describe|what(?:'s|\s+is|\s+does|\s+do)|tell\s+me\s+about|show(?:\s+me)?|give\s+me)\b.*?\b(?:the\s+)?(?P<name>{_SECTION_NAMES})\s+(?:section|part|chapter)\b|^(?:summari[sz]e|what\s+does)\s+the\s+(?P<name_b>{_SECTION_NAMES})\b(?:\s+say)?\s*\??$")
_LIMITATIONS_QUESTION = re.compile(r"\b(?:limitations?|weaknesses|shortcomings|drawbacks|future\s+work)\b")
_LIMITATIONS_OPENING = re.compile(r"^(?:limitations?|future\s+work)\b", re.IGNORECASE)
_GREEK = {name: letter for name, letter in zip("alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi omicron pi rho sigma tau upsilon phi chi psi omega".split(), "αβγδεζηθικλμνξοπρστυφχψω")}
_SYMBOL_QUESTION = re.compile(r"^\s*(?:what|which)\s+(?:does|do|is|are)\s+(?:the\s+)?(?:symbol\s+)?(?P<sym>[^\s?]+)\s+(?:stand\s+for|denote|denotes|mean|means|represent|represents|refer\s+to|refers\s+to)\s*\??\s*$|^\s*what\s+is\s+(?:the\s+)?(?:symbol\s+)?(?P<sym2>[^\s?]+)\s*\??\s*$", re.IGNORECASE)
_DEFINING_CUE = re.compile(r"\b(?:denote[sd]?|is\s+(?:the|a|an)|are\s+(?:the|a|an)|namely|called|refers?\s+to|stands?\s+for|where|let|define[sd]?)\b", re.IGNORECASE)
_BRACKET_QUESTION = re.compile(r"^\W*(?:what(?:'s|\s+is|\s+are|\s+does)?|who\s+wrote|which\s+paper\s+is|explain|show(?:\s+me)?)?\s*(?:citation\s+|reference\s+|ref\.?\s+)?\[\s*(\d{1,3})\s*\]\W*(?:\s+(?:mean|refer\s+to|say))?\W*$", re.IGNORECASE)
_REFERENCE_NUMBER = re.compile(r"\b(?:reference|ref\.?|citation|bibliography entry)\s*(?:number\s*|no\.?\s*|#\s*|\[)?\s*(\d{1,3})\b(?!\s*(?:policy|model))", re.IGNORECASE)
_PAPER = r"(?:this|the)\s+(?:paper|article|work|study)|it"
_METADATA_QUESTIONS = (
    ("title", re.compile(rf"\b(?:what\s+is\s+the\s+(?:title|name)\s+of\s+(?:{_PAPER})|what\s+is\s+(?:{_PAPER})\s+(?:called|titled)|what(?:'s|\s+is)\s+(?:this|the)\s+paper'?s\s+(?:title|name)|^(?:the\s+)?title\s*\??$)", re.IGNORECASE)),
    ("count", re.compile(r"\bhow\s+many\s+(?:authors|people|researchers|writers)\b|\bnumber\s+of\s+authors\b", re.IGNORECASE)),
    ("arxiv", re.compile(r"\barxiv\s+(?:id|identifier|number)\b", re.IGNORECASE)),
    ("venue", re.compile(rf"\bwhere\s+(?:was|is)\s+(?:{_PAPER})\s+(?:published|presented|accepted|appear)|\b(?:which|what)\s+(?:venue|conference|journal|workshop)\b|\bpublished\s+(?:at|in)\s+(?:which|what)\b", re.IGNORECASE)),
    ("date", re.compile(rf"\bwhen\s+(?:was|is)\s+(?:{_PAPER})\s+(?:published|released|written|presented|posted|accepted)|\b(?:which|what)\s+year\s+(?:was\s+)?(?:{_PAPER})\s+(?:published|released|written)|\bpublication\s+(?:date|year)\b", re.IGNORECASE)),
)
_VENUE_LINE = re.compile(r"(?P<name>(?:\d+(?:st|nd|rd|th)\s+)?(?:Annual\s+)?(?:Conference|Workshop|Symposium|Meeting)\s+(?:on|of)\s+[A-Z][^()\n]{3,120}?)\s*\((?P<short>[A-Z][A-Za-z\-]{1,15})\s+(?P<year>(?:19|20)\d\d)\)")
_ARXIV_STAMP = re.compile(r"arXiv:(?P<id>\d{4}\.\d{4,5})(?P<version>v\d+)?(?:\s*\[[^\]\n]{1,20}\])?(?:\s+(?P<date>\d{1,2}\s+[A-Z][a-z]{2}\s+(?:19|20)\d\d))?")


def stamp_page(paper, line):
    """The number of the first page whose text holds `line`, or None."""
    return next((getattr(page, "page_number", None) for page in getattr(paper, "pages", None) or [] if line in (getattr(page, "text", "") or "")), None)


# Everyday wording of the same questions (23 Dec 2026): "What is the abstract about?", "What are the conclusions?", "What does the paper conclude?". Only the names of a paper's standard parts
# count, so "What is the attention mechanism about?" stays a concept question.
_SECTION_EVERYDAY = re.compile(r"^(?:please\s+)?what(?:'s|\s+is|\s+are)\s+(?:the\s+)?(?:paper'?s\s+|main\s+)?(?P<name_c>abstract|introduction|conclusions?|discussion)(?:\s+of\s+(?:this|the)\s+paper)?(?:\s+about)?\s*\??$"
                               r"|^(?:please\s+)?what\s+does\s+(?:the|this)\s+(?:paper|article|work|study)\s+conclude\b")
# "What is the main contribution of this paper?", "What problem does this paper address?", "What does the paper propose?": the paper's own summary of itself, which is its abstract (26 Dec 2026).
_PAPER_SUMMARY = re.compile(r"^(?:please\s+)?(?:(?P<summary>)what(?:'s|\s+is|\s+are)\s+(?:the\s+)?(?:main|key|central|primary)\s+(?:contributions?|idea|ideas|goal|aim|point|findings?|results?)(?:\s+of\s+(?:this|the)\s+(?:paper|article|work|study))?"
                            r"|(?P<summary_b>)what\s+(?:problem|task|question|gap)\s+(?:does|do|is)\s+(?:this|the)\s+(?:paper|article|work|study)\s+(?:address|solve|tackle|study|aim\s+to\s+solve|try\s+to\s+solve)"
                            r"|(?P<summary_e>)what(?:'s|\s+is)\s+(?:this|the)\s+(?:notebook|document|tutorial|chapter|text)\s+about"
                            r"|(?P<summary_c>)what\s+(?:does|did)\s+(?:this|the)\s+(?:paper|article|work|study)\s+(?:propose|introduce|present|contribute|show|find|do)"
                            r")\s*\??$", re.IGNORECASE)
def _tabular(text):
    """Whether a paragraph is a table's text rather than prose: few of its words are ordinary words, or it is a header row of figures ("N respondents GPT-4 (S) win % ...")."""
    words = str(text).split()
    plain = sum(bool(re.fullmatch(r"[A-Za-z][a-z]+[,.;:]?", w)) for w in words)
    return bool(words) and (plain / len(words) < 0.5 or str(text).count("%") >= 3)


_ASKS_A_SETTING = re.compile(r"\b(?:size|sizes|rate|rates|length|lengths|number|count|dimension|dimensions|value|values|ratio|threshold|width|depth)\s*(?:of\s+(?:the\s+)?[\w\- ]+?)?\s*$", re.IGNORECASE)  # what a measure word ends: "window size", "number of layers"
_AUTHORS_QUESTION = re.compile(r"\bwho\s+(?:are|is|were)\s+the\s+(?:paper'?s\s+)?authors?\b|\bwho\s+(?:wrote|authored)\s+(?:this|the)\s+(?:paper|article)\b|\bauthors?\s+of\s+(?:this|the)\s+(?:paper|article)\b", re.IGNORECASE)
def _ordinal(n):
    """1 -> '1st', 2 -> '2nd', 11 -> '11th', 23 -> '23rd'."""
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


_AUTHOR_ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10, "last": 0}
_AUTHOR_COUNT_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
# "Who is the first author?", "Who is the paper's last author?", "Who are the first three authors?"; "author" must follow, so "Who is the first expert chosen?" is not one (26 Dec 2026)
_AUTHOR_ORDINAL_QUESTION = re.compile(r"\b(?:who|name|list|what|which)\b.*?\bthe\s+(?:paper'?s\s+)?(?:(?P<which>" + "|".join(_AUTHOR_ORDINALS)
                                      + r"|\d{1,3}(?:st|nd|rd|th))|first\s+(?P<many>" + "|".join(_AUTHOR_COUNT_WORDS) + r"|\d{1,2}))\s+(?:listed\s+|named\s+)?authors?\b", re.IGNORECASE)
_MODEL_SIZE = re.compile(r"^(?:\d+(?:\.\d+)?[bmkt]|\d+x\d+(?:\.\d+)?[bmkt]|v\d+(?:\.\d+)?)$")
_TABLE_COMPARISON = re.compile(r"\b(?:higher|lower|better|worse|best|compare[sd]?|comparison|versus|vs\.?|outperform(?:s|ed)?|beats?|ahead\s+of|behind|surpass(?:es|ed)?|exceeds?|exceeded)\b", re.IGNORECASE)
_HIGHER_PHRASE = re.compile(r"higher\s+(?:is|are)\s+better|\u2191", re.IGNORECASE)
_HIGHER_METRIC = re.compile(r"\b(?:accuracy|acc|f1|precision|recall|auc|auroc|bleu|rouge|map|miou|iou|dice|psnr|ssim|c-?index|r2)\b", re.IGNORECASE)
_LOWER_PHRASE = re.compile(r"lower\s+(?:is|are)\s+better|\u2193", re.IGNORECASE)  # a caption that says the smallest figure wins
_LOWER_METRIC = re.compile(r"\b(?:error|loss|perplexity|ppl|fid|rmse|mae|mse|wer|cer|latency|time\s+per|runtime|cost)\b", re.IGNORECASE)  # a column that measures something smaller is better for
_TABLE_SUPERLATIVE = re.compile(r"\bwhich\b(?:(?!\bor\b).)*?\b(?:(?P<best>best|highest|top)|(?P<worst>worst|lowest)|benefits?\s+(?:the\s+)?(?P<most>most|least)\b)", re.IGNORECASE)
_TABLE_DIFFERENCE = re.compile(r"\bhow\s+(?:many|much)\b[^?]*\b(?:higher|lower|better|worse|ahead|behind|beats?|outperform(?:s|ed)?|surpass(?:es|ed)?|exceeds?)\b|\bby\s+how\s+(?:many|much)\b|\bdifference\b|\bgap\b", re.IGNORECASE)


def _lower_is_better(column, sample):
    """Whether the smallest figure of a results column is the best one. The column's own name decides first, then the direction the caption
    gives that column, then a caption that states only one direction ("Accuracy (higher is better) and FID (lower is better)" states two)."""
    if _LOWER_PHRASE.search(column) or _LOWER_METRIC.search(column):
        return True
    if _HIGHER_PHRASE.search(column) or _HIGHER_METRIC.search(column):
        return False
    if not _LOWER_PHRASE.search(sample):
        return False
    if not _HIGHER_PHRASE.search(sample):
        return True
    own = re.search(re.escape(column) + r"\W{0,3}(?P<way>higher|lower|\u2191|\u2193)", sample, re.IGNORECASE)
    return own is not None and own.group("way").lower() in ("lower", "\u2193")


def _shown_figure(number):
    if 0 < abs(number) < 1:  # a gap of 0.002 between two scores is not 0
        return f"{number:.3g}"
    return f"{number:.2f}".rstrip("0").rstrip(".")


def _difference_told(numbers, top, tied):
    """The sentence that tells the difference of two compared table figures [(number, row, header, shown)], in the unit they share: percentage points for two percentages, points for two plain
    scores; a percentage against a plain score is not a difference, and none is given (29 Dec 2026)."""
    kinds = {"%" in str(shown) for *_, shown in numbers}
    if len(kinds) > 1:
        return "One figure is a percentage and the other is not, so I give no difference between them."
    unit = "percentage points" if kinds == {True} else "points"
    gap = abs(numbers[0][0] - numbers[1][0])
    return "They are tied: the difference is 0." if tied else f"{top} is higher by {_shown_figure(gap)} {unit} (+{_shown_figure(gap)})."


_YES_NO = re.compile(r"^\s*(?:does|do|did|is|are|was|were|has|have|can|could)\b", re.IGNORECASE)
_LOWER_WORDS = re.compile(r"\b(?:lower|worse|behind|below|less)\b", re.IGNORECASE)


_SETTINGS_CAPTION = re.compile(r"hyper-?\s?parameters?|\bsettings\b|configuration", re.IGNORECASE)
_SETTING_LABEL = re.compile(r"optimi[sz]er|activation|dropout|learning ?rate|\blr\b|batch|epochs?\b|layers?\b|nodes?\b|hidden|momentum|decay|\breg\b|regulari[sz]ation|warm-?up|\bseed\b|temperature|\bsteps?\b", re.IGNORECASE)


def _holds_settings(rows):
    """Whether a table's rows are settings (Dropout, Momentum), and not models compared "under different hyper-parameter settings" whose scores can be ranked."""
    return 2 * sum(bool(_SETTING_LABEL.search(row.get("row_label") or "")) for row in rows) >= len(rows)


_LOWER_IS_ASKED = re.compile(r"\b(?:lower|higher|smaller|larger|greater|less|more|below|above)\b", re.IGNORECASE)  # the question names the direction itself


def _verdict_told(question, numbers, names, spoken, key):
    """"Yes. " or "No. " for a yes-or-no comparison of two table figures ("Does Mixtral beat LLaMA 2 70B on MMLU?", "Is Mistral 7B lower than Mixtral on MMLU?"): the model the question names
    first is the subject, and it is asked to be higher unless the question says lower or behind. '' for any other question (29 Dec 2026)."""
    if not _YES_NO.match(question) or len(numbers) != 2:
        return ""
    where = [spoken.find(f" {key(name).split()[0]} ") if key(name).split() else -1 for name in names]
    if min(where) < 0:
        return ""
    subject = where.index(min(where))
    mine, other = numbers[subject][0], numbers[1 - subject][0]
    if mine == other:
        return "No, they are tied. "
    row, header = numbers[subject][1], numbers[subject][2]
    column = header if names[subject] != _plain(header) else row.get("row_label") or ""
    judged = not _LOWER_IS_ASKED.search(question) and _lower_is_better(re.sub(r"\s*\([^)]*\)$", "", column).strip(), row.get("sentence") or "")
    wants_lower = bool(_LOWER_WORDS.search(question)) != judged  # "better" on an error or FID column asks for the smaller figure, "worse" for the larger one
    return ("Yes" if (mine < other if wants_lower else mine > other) else "No") + (" (lower is better here). " if judged else ". ")


def _condition_cells(found):
    """({(table, model, benchmark): {condition: (figure, row)}}, the cells that hold both figures themselves) of the figures `found`, from paired cells ("GSM8K (standard / CoT): 17.9 56.9") and from
    the model's condition rows ("PaLM 540B (standard)", "PaLM 540B (chain of thought)"). One cell that holds both figures is the most direct evidence of a change."""
    cells: dict = {}
    paired: set = set()
    for _, row, header, value in sorted(found, key=lambda item: item[0]):
        base = re.sub(r"\s*\((?:standard|chain of thought|\+ ext\. calc)\)$", "", row["row_label"]).strip()
        spot = cells.setdefault((row.get("table"), base, re.sub(r"\s*\([^)]*\)$", "", header).strip()), {})
        pairs = (row.get("values") or {}).get(header) or []
        if pairs:
            spot.update({condition: (number, row) for condition, number in pairs})
            paired.add((row.get("table"), base, re.sub(r"\s*\([^)]*\)$", "", header).strip()))
        elif (own := re.search(r"\((standard|chain of thought|\+ ext\. calc)\)$", row["row_label"])) and _cell_number(value) is not None:
            spot[{"chain of thought": "CoT"}.get(own.group(1), own.group(1))] = (value, row)
    return cells, paired


_CONDITION_SPELLINGS = (("CoT", re.compile(r"chain[\s-]+of[\s-]+thought|\bcot\b", re.IGNORECASE)), ("standard", re.compile(r"\bstandard\b", re.IGNORECASE)),
                        ("+ ext. calc", re.compile(r"external\s+calculator|\bext\.?\s*calc", re.IGNORECASE)))


def _conditions_named(question):
    """The prompting conditions the question names, in the order it names them: ["CoT", "standard"] for "Is chain of thought better than standard ...?" (29 Dec 2026)."""
    hits = [(m.start(), name) for name, pattern in _CONDITION_SPELLINGS for m in [pattern.search(question)] if m]
    return [name for _, name in sorted(hits)]


_BASELINE = re.compile(r"\b(?:over|than|versus|vs\.?|from|relative\s+to|compared\s+(?:to|with)|to|beyond)\s+(?:the\s+)?(?P<name>chain[\s-]+of[\s-]+thought|cot|standard(?:\s+prompting)?)\b", re.IGNORECASE)


def _baseline_named(question):
    """The condition a question measures a change from ("... add over standard prompting", "... add to chain of thought"), else None (29 Dec 2026)."""
    found = _BASELINE.search(question)
    if not found:
        return None
    return "standard" if found.group("name").lower().startswith("standard") else "CoT"


_ROW_TAG = re.compile(r"^(?P<base>.+?)\s*\((?P<tag>standard|chain of thought|\+ ext\. calc)\)$")
_TABLE_LOOSE = re.compile(r"\bhow\s+(?:does|do|did)\b.+\b(?:do|perform|fare)\b.*\bon\b|\bwhat\s+(?:does|do|did)\b.+\bscore\b", re.IGNORECASE)


_QUALIFIER_STOP = frozenset("""the a an of on in at for with to by and or what does do did is are was score scores scored how which who model models paper table tables value result results get gets
got using use uses used than versus vs between compared higher lower better worse best worst much many
improve improves improved increase increases increased raise raises raised boost boosts boosted help helps helped change changes changed hurt hurts lower lowers lowered
reduce reduces reduced drop drops dropped add adds added gain gains over beat beats beaten ahead behind outperform outperforms outperformed surpass surpasses surpassed exceed exceeds exceeded point points percentage""".split())
_TABLE_DELTA = re.compile(r"\b(?:how\s+much|by\s+how\s+much|how\s+many\s+points)\b.*\b(?:improve|increase|raise|boost|help|change|hurt|lower|reduce|drop)(?:s|d|ed)?\b", re.IGNORECASE)
def _delta_asked(question):
    """Whether the question asks how much a prompting condition changes a figure: "How much does chain of thought improve ...?", and "How much does an external calculator add to ...?" (29 Dec 2026)."""
    return bool(_TABLE_DELTA.search(question) or (_TABLE_ADD.search(question) and _conditions_named(question)))


_TABLE_ADD = re.compile(r"\b(?:how\s+(?:much|many\s+points)|what)\b.*\b(?:add|adds|added|gain|gains)\b", re.IGNORECASE)  # only a delta question when it names a prompting condition


def _qualifier_words(text):
    """The words of `text` that can qualify a table figure, its spellings made one ("chain of thought" is "cot", "external calculator" and "ext. calc" are "extcalc", "standard
    prompting" is "standard") (28 Dec 2026)."""
    text = re.sub(r"chain[\s-]+of[\s-]+thought", "cot", str(text).lower())
    text = re.sub(r"\bext(?:ernal)?\.?\s*calc(?:ulator)?\.?(?![a-z])", "extcalc", text)
    text = re.sub(r"\bstandard\s+prompting\b", "standard", text)
    return {w for w in re.findall(r"[a-z][a-z0-9]*", text.replace("-", "")) if w not in _QUALIFIER_STOP}


def _plain(label):
    """A table label without its parenthesised note: "MMLU (MCQ in 57 subjects)" -> "MMLU"."""
    return re.sub(r"\s*\([^)]*\)", "", str(label)).strip()


_DELTA_AFTER = re.compile(r"\s*\([+\-−–]\d+(?:\.\d+)?\)$")


def _names_version(paper, family, version):
    """Whether the paper's text names `family` with `version` ("GPT-3", "GPT 3"): the evidence that its table's "GPT" rows are that model."""
    text = " ".join(str(getattr(page, "text", "")) for page in getattr(paper, "pages", None) or [])
    return bool(re.search(rf"(?<![\w-]){re.escape(family)}[-\s]?{re.escape(version)}(?![\w.])", text, re.IGNORECASE))


def _flat_text(text):
    """Page text on one line, a word broken over a line end ("5-\nshot") joined."""
    return " ".join(re.sub(r"-\n(?=\w)", "-", str(text)).split())


_FIGURE = r"[-+]?\d+(?:\.\d+)?"
_INTERVAL = rf"[(\[]\s*{_FIGURE}\s*(?:,|\u2013|-|to)\s*{_FIGURE}\s*[)\]]"
_SPREAD = re.compile(rf"\s*(?:{_INTERVAL}|(?:\u00b1|\+/-)\s*\d+(?:\.\d+)?)$")
_SCIENTIFIC = re.compile(rf"^({_FIGURE})(?:e|\s*[x\u00d7]\s*10\s*\^?\s*)([-+]?\d+)$", re.IGNORECASE)


def _cell_number(value):
    """The number a single-value cell holds ("70.6%" -> 70.6, "2.922e-4", "0.643 (0.639,0.647)" and "71.2 \u00b1 0.3" by their estimate, "88.5*" without its mark), None for an empty or multi-value cell."""
    text = str(value).replace("\u2212", "-").replace("%", "").strip().strip("*\u2020\u2021\u00a7").strip()
    text = _SPREAD.sub("", text).strip("*\u2020\u2021\u00a7 ")
    if re.fullmatch(r"[-+]?\d{1,3}(?:,\d{3})+(?:\.\d+)?", text):
        text = text.replace(",", "")
    scientific = _SCIENTIFIC.match(text)
    if scientific:
        return float(f"{scientific.group(1)}e{scientific.group(2)}")
    return float(text) if re.fullmatch(_FIGURE, text) else None


# The benchmark names a paper's table abbreviates in its headers (Mixtral's Table 2: HellaS, WinoG, Arc-e, Arc-c, NQ, TriQA, HumanE), by the header as `key` writes it (29 Dec 2026).
def _family_follows(asked, name):
    """Whether the question names the family that begins `name` without naming another size or version after it: "Mixtral" (then "better") is "Mixtral 8x7B", "LLaMA 1 33B" is not "LLaMA 2 70B"."""
    words = name.split()
    for n in range(len(words) - 1, 0, -1):
        prefix = " ".join(words[:n])
        if f" {prefix} " in asked:
            after = asked.split(f" {prefix} ", 1)[1].split()[:1]
            return not after or not re.match(r"\d", after[0]) or after[0] == words[n]
    return True


_HEADER_ALIASES = {"hellas": ("hellaswag",), "winog": ("winogrande",), "arce": ("arc easy", "arc e"), "arcc": ("arc challenge", "arc c"),
                   "nq": ("natural questions", "naturalquestions"), "triqa": ("trivia qa", "triviaqa"), "humane": ("human eval", "humaneval")}


def _with_header_aliases(paper, asked, key):
    """(`asked` with the abbreviated header of a table added for every benchmark the question spells out in full, the words of those spellings): `asked` is the question as `key` writes
    it, between spaces. Only a header a table of this paper really has is added: "ARC Easy" is Mixtral's "Arc-e" column, never "ARC Challenge" (Arc-c), and a paper with no such header gets no new name."""
    from backend.evidence import table_row_passages

    headers = {key(h) for r in table_row_passages(paper) for h in (r.get("headers") or [])}
    hits = {name: [full for full in spelled if f" {key(full)} " in asked] for name, spelled in _HEADER_ALIASES.items() if name in headers}
    hits = {name: found for name, found in hits.items() if found}
    words = {w for found in hits.values() for full in found for w in key(full).split()}  # the benchmark's own words are its name, not qualifiers of it
    return (asked + " ".join(hits) + " " if hits else asked), words | _qualifier_words(" ".join(words))


_GENERIC_HEADER = re.compile(r"^(?:models?|methods?|names?|systems?|approach(?:es)?|settings?|column \d+|size|params?|parameters?|#\s*params?)$")
_BARE_SIZE = re.compile(r"^~?\d+(?:\.\d+)?\s*[BMKT]$", re.IGNORECASE)
_NTH_EQUATION = re.compile(r"\bthe\s+(?P<nth>" + "|".join(_AUTHOR_ORDINALS) + r"|\d{1,3}(?:st|nd|rd|th))\s+(?:equation|formula)\b", re.IGNORECASE)
_INTRODUCED_QUESTION = re.compile(r"^\s*(?:(?:which|what)\s+(?:paper|work|study|article|reference|publication)\s+(?:first\s+)?|who\s+(?:first\s+)?)(?:introduced|proposed|presented|developed|invented|created|came up with)\s+(?P<subject>.+?)\s*\??\s*$", re.IGNORECASE)
_EQUATION_NUMBER = re.compile(r"\b(?:eqs?|equations?|formulas?|formulae)\b\.?\s*(?:no\.?\s*|number\s*|#\s*)?\(?\s*(\d{1,3})\s*\)?(?![\d.]*\d)", re.IGNORECASE)
_OBJECTIVE_QUESTION = re.compile(r"^\s*(?:(?:what|which)\s+(?:is|are)\s+|(?:show|give|state|explain|write|tell)\s+(?:me\s+)?)(?:the\s+)?(?:(?P<named>.+?)\s+(?:loss|objective)(?:\s+function)?|(?:loss|objective)(?:\s+function)?\s+(?:of|for|in|used\s+by)\s+(?P<method>.+?))\s*[?.!]?\s*$", re.IGNORECASE)  # "What is the DPO loss?", "What is the objective of DPO?"; not "How does X relate to the DPO loss?"
_OBJECTIVE_WORD = re.compile(r"\b(?:loss|objective)\b")
_OBJECTIVE_STOP = frozenset("what which who how why when where does did the this that these those paper papers model models method methods loss objective function functions training train trained used use uses using show tell give explain describe equation equations formula formulas for with and are was were has have its their our from about into than then work works".split())


# Study, time and readiness questions about a paper in which no known concept was found: say so instead of a verdict or a placeholder.
NO_CONCEPTS_ANSWER = ("No concepts this release knows were detected in this paper, so there is no study plan and I cannot say "
                      "whether you are ready; check that the PDF has selectable text, or try a paper in a covered area (machine learning).")


_EVIDENCE: ContextVar[list] = ContextVar("rule_based_tutor_evidence", default=[])  # the paper evidence a structured answer (equation, reference, author) was made from, for the response's citations


def _cite(passage_id, quote, page_number=None, section="", **extra):
    """Record one piece of paper evidence behind the answer being built (a copy of what the paper or its parsed bibliography holds, never composed): {passage_id, quote, sentence, page_number, section}."""
    quote = " ".join(str(quote or "").split())
    if quote and passage_id:
        _EVIDENCE.set([*_EVIDENCE.get(), {"passage_id": str(passage_id), "quote": quote, "sentence": quote, "page_number": page_number, "section": section or "", **extra}])


EXTRACTIVE_PREFIX = "I could not answer this with a prepared explanation"

# No prepared answer and no paragraph of the paper holds evidence for the question. The closing sentence is kept because clients recognise it.
_PURE_DEFINITION = re.compile(r"^(?:what(?:'s| is| are)|define|explain|tell me about|describe)\b[\w\- ]{0,60}\??$")  # 'What is softmax?': the definition alone answers it

NO_EVIDENCE_ANSWER = ("I could not find a passage in this paper that answers that question, so I will not guess. "
                      "A tutoring model has not yet been configured, so I can only answer from the paper's text.")


# Shown with a placeholder answer: the question matched nothing the built-in tutor can answer, so say what it can.
ANSWERABLE_HINT = ("Questions this release can answer: 'What is <concept>?' for a concept in the study plan, "
                   "'What should I study first?', 'How long will it take?', 'How difficult is it?', 'Am I ready?', "
                   "'How much have I completed?', 'Which prerequisites does <concept> need?', 'Which equations are in the paper?', "
                   "'What does Figure 1 show?', 'What does section 2 say?', 'Summarize this paper' and 'Quiz me'.")


class _AdaptedPaper:
    """`paper` seen through its session's adapted plan (adaptive_plan.session_report): the plan steps, study progress and readiness the session view, the calendar and the plan file
    give, so the tutor never calls a paper ready while a step the learner's assessed answers planned again is unstudied (26 Dec 2026). Everything else is the paper's own."""

    def __init__(self, paper, report):
        from types import SimpleNamespace

        self._paper = paper
        steps = [step for step in report.get("learning_plan", []) if not step.get("skipped")]
        self.learning_plan = [SimpleNamespace(concept=step["concept"], order=step.get("step", position), estimated_hours=step["estimated_hours"], reinstated=bool(step.get("reinstated")))
                              for position, step in enumerate(steps, 1)]
        time = report.get("study_time")
        planned = {step.concept for step in self.learning_plan}
        self.math_steps = [SimpleNamespace(concept=item["concept"], estimated_hours=item["hours"]) for item in (time or {}).get("step_hours", []) if isinstance(time, dict)
                           and item.get("concept") not in planned and str(item.get("concept", "")).startswith("Math:")]  # the mathematics steps the session view counts (28 Dec 2026)
        if isinstance(time, dict) and "remaining_hours" in time and not time.get("adapted"):
            self.adapted_remaining_hours = round(float(time["remaining_hours"]), 1)  # the session view's remaining hours, mathematics included, adapted or not (28 Dec 2026)
        if isinstance(time, dict) and time.get("adapted"):  # the adapted hours and days the session view gives, not the analysis's base estimate (27 Dec 2026)
            self.study_time = SimpleNamespace(total_hours=time.get("total_hours", 0), recommended_days=time.get("recommended_days", 1),
                                              average_hours_per_day=time.get("hours_per_day", 0), daily_hours=time.get("daily_hours"), schedule=time.get("schedule", []))
            self.adapted_remaining_hours = round(float(time.get("remaining_hours", 0)), 1)
        self.study_progress = [SimpleNamespace(concept=item["concept"], completed=bool(item.get("completed"))) for item in report.get("study_progress", [])]
        readiness = report.get("readiness")
        self.readiness = SimpleNamespace(**readiness) if isinstance(readiness, dict) else getattr(paper, "readiness", None)

    def __getattr__(self, name):
        return getattr(self._paper, name)


def _adapted_paper(paper, session):
    """The paper as its session's adapted plan schedules it, or the paper itself when the session has no report or nothing was adapted."""
    if session is None or not getattr(session, "report", None):
        return paper
    from backend import adaptive_plan

    adapted = adaptive_plan.session_report(session)
    if adapted is session.report and not isinstance(adapted.get("study_time"), dict):
        return paper
    return _AdaptedPaper(paper, adapted)  # unadapted too: the session's own report holds the hours of the mathematics steps the analysis's estimate leaves out (28 Dec 2026)
