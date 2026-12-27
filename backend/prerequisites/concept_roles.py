"""The role each detected concept plays in a paper: what the paper itself contributes, what it builds on, and what it only names in passing.

* contribution: the concept is named in the paper's title, or in a sentence of the front matter, abstract or introduction in which the paper says it proposes, introduces or presents it (`CUE`). Its
  evidence is that exact sentence with its page. A paper's own contribution is not something the reader must know beforehand.
* incidental: in a paper of at least MIN_WORDS words, at most INCIDENTAL_MENTIONS counted mentions, none of them in an instructional (Background, Preliminaries, Method...) section: the paper names it, it does not use it.
* background: every other concept. A background concept the paper uses repeatedly (BACKGROUND_MENTIONS mentions) in at least BACKGROUND_SECTIONS sections, without defining it, is something the reader is
  expected to know already (`background_prerequisites`).
Rule-based and deterministic; the thresholds are reasoned values checked against six real papers whose prerequisite labels are AI-written and PROVISIONAL, not tuned on human ground truth."""
from typing import Any
import re

from backend.concepts.ml_expansion import ESTABLISHED
from backend.evidence import _pattern, quotable_sentences

INCIDENTAL_MENTIONS, BACKGROUND_MENTIONS, BACKGROUND_SECTIONS = 2, 6, 3

MIN_WORDS = 2000  # a document shorter than this is a note or an abstract: a concept it names twice is not 'in passing' (there is no body for it to pass through)
CUE = re.compile(r"\b(?:we|this (?:paper|work|study|article)|our (?:work|method|approach|model|models|framework))\s+(?:\w+\s+){0,2}?(?:propose|introduce|present|develop|release|describe|call|study|design)\w*", re.IGNORECASE)
_FRONT = re.compile(r"^(?:front matter|abstract|\d*\.?\s*introduction|summary)\b", re.IGNORECASE)
_DEFINITION = re.compile(r"\b(?:is|are|refers? to|denotes?|is defined as|is called|we define)\b\s+(?:an?|the)\b", re.IGNORECASE)


_PREPOSITION = re.compile(r"\b(?:of|in|for|from|with|over|on|to|by|via|than|against)\b", re.IGNORECASE)


def _is_object_of_cue(sentence, pattern):
    """Whether the concept is what the sentence's 'we propose / introduce / present' is about: it follows the cue within six words with no preposition between (\"we propose Direct Preference Optimization\", not
    \"we introduce a new parameterization of the reward model in RLHF\", which is about a reward model and mentions RLHF as the setting)."""
    for cue in CUE.finditer(sentence):
        match = pattern.search(sentence, cue.end())
        if match:
            between = sentence[cue.end():match.start()]
            if len(between.split()) <= 6 and not _PREPOSITION.search(between):
                return True
    return False


def is_full_paper(paper):
    """Whether the paper has at least MIN_WORDS words of body text: only then is a single mention 'in passing' (a note or an abstract names what it discusses)."""
    return sum(len((p.content or "").split()) for p in getattr(paper, "paragraphs", []) or []) >= MIN_WORDS


def classify(paper):
    """{concept name: {"role", "mentions", "evidence": [{sentence, page_number, section, why}]}} for the paper's detected concepts."""
    from backend.concepts.concept_registry import ConceptRegistry
    from backend.concepts.rule_based_concept_detector import section_mentions
    from backend.prerequisites.missing_prerequisite_analyzer import section_role, section_roles

    registry = {c.name: c for c in ConceptRegistry(custom=True).all()}
    title = " ".join(str(getattr(getattr(paper, "metadata", None), "title", "") or "").split())
    sentences = [(section, sentence, page) for _, _, _, section, sentence, page in quotable_sentences(paper)] if getattr(paper, "paragraphs", None) else []
    roles = section_roles([s.title for s in getattr(paper, "sections", [])])
    where: dict[str, Any] = {}
    for section, found in (section_mentions(paper) if getattr(paper, "paragraphs", None) else {}).items():
        for name, count in found["concepts"].items():
            where.setdefault(name, []).append((section, roles.get(section) or section_role(section), count))
    long_enough = is_full_paper(paper)
    result = {}
    for concept in getattr(paper, "concepts", []):
        pattern = _pattern(registry[concept.name]) if concept.name in registry else None
        occurrences = getattr(concept, "occurrences", None)
        mentions: int = occurrences if isinstance(occurrences, int) else 0
        places = where.get(concept.name, [])
        evidence, role = [], "background"
        if pattern is not None and title and pattern.search(title) and concept.name not in ESTABLISHED:  # a classic method named in a title is applied by the paper, not introduced
            evidence.append({"sentence": title, "page_number": 1, "section": "Title", "why": "named in the paper's title"})
        if pattern is not None and mentions >= 3 and concept.name not in ESTABLISHED:
            for section, sentence, page in sentences:
                if _FRONT.match(section) and _is_object_of_cue(sentence, pattern):
                    evidence.append({"sentence": sentence, "page_number": page, "section": section, "why": "the paper says it proposes or presents it"})
                    break
        if evidence:
            role = "contribution"
        elif long_enough and mentions <= INCIDENTAL_MENTIONS and not any(kind == "instructional" for _, kind, _ in places):
            role = "incidental"
        result[concept.name] = {"role": role, "mentions": mentions, "sections": len(places), "evidence": evidence}
    return result


def background_prerequisites(paper, roles=None):
    """The names of background concepts the reader is expected to know: used at least BACKGROUND_MENTIONS times across at least BACKGROUND_SECTIONS sections and not defined by the paper (no sentence
    of the form 'X is a ...')."""
    from backend.concepts.concept_registry import ConceptRegistry

    roles = roles if roles is not None else classify(paper)
    registry = {c.name: c for c in ConceptRegistry(custom=True).all()}
    sentences = [sentence for _, _, _, _, sentence, _ in quotable_sentences(paper)] if getattr(paper, "paragraphs", None) else []
    found = []
    for name, info in roles.items():
        if info["role"] != "background" or info["mentions"] < BACKGROUND_MENTIONS or info["sections"] < BACKGROUND_SECTIONS or name not in registry:
            continue
        if name in ESTABLISHED or not _defined(registry[name], sentences):  # a paper's recap of a classic method does not teach it to a newcomer
            found.append(name)
    return found


def _defined(concept, sentences):
    """Whether the paper defines the concept itself (a sentence of the form 'X is a ...'): a concept the paper explains is not one the reader must bring."""
    pattern = _pattern(concept)
    return any((m := pattern.search(sentence)) and m.start() < 40 and _DEFINITION.match(sentence[m.end():m.end() + 25].lstrip(" ,")) for sentence in sentences)


PRESUPPOSE_CUE = re.compile(r"\b(?:(?:is|are|was|were)\s+based\s+on|builds?\s+(?:up)?on|built\s+(?:up)?on|follows?\s+(?:the|an?)|we\s+(?:adopt|employ|follow|start\s+from)|as\s+in\s+(?:a|an|the)|same\s+(?:architecture|model|backbone|setup)\s+as|vanilla)\b", re.IGNORECASE)
MAX_CUE_GAP = 6  # words between the cue and the concept it presupposes
TAUGHT_SENTENCES = 3  # sentences of instructional sections naming a concept beyond which the paper is teaching it
GRAPH_MIN_MENTIONS, GRAPH_MIN_SECTIONS = 3, 2  # a graph path recommends a concept only if the paper itself uses it this much (one passing mention of the Transformer in DPO is not a presupposition)


def presupposed_edges():
    """[{concept, presupposes: [..], rationale}] of prerequisite_graph.json: the weak, paper-gated edges (see its presupposed_note)."""
    import json
    from pathlib import Path

    data = json.loads((Path(__file__).resolve().parent / "prerequisite_graph.json").read_text(encoding="utf-8"))
    return data.get("presupposed_edges", [])


def presupposed(paper, roles=None, listed=()):
    """[{name, via, evidence}] of concepts the paper presupposes without the table or the repeated-use rule having found them, each with its proof:
    * via "cue": a sentence outside related work says the paper is based on, builds on, follows or adopts the concept (the cue, then at most MAX_CUE_GAP words, then the concept). `evidence` is that exact sentence with its page and section;
    * via "graph": a concept the paper uses (not incidental) presupposes it by a presupposed edge, and the paper uses it itself (at least GRAPH_MIN_MENTIONS mentions in GRAPH_MIN_SECTIONS sections). `evidence` is the path [using, presupposed] and the edge's rationale.
    A concept that is the paper's own contribution is never presupposed (a paper does not require its reader to know what it proposes), neither is one the paper defines or works through itself (TAUGHT_SENTENCES sentences of its instructional sections), and neither is one already listed. One hop only: a graph path never chains."""
    from backend.concepts.concept_registry import ConceptRegistry
    from backend.prerequisites.missing_prerequisite_analyzer import section_role

    roles = roles if roles is not None else classify(paper)
    registry = {c.name: c for c in ConceptRegistry(custom=True).all()}
    skip = set(listed) | {name for name, info in roles.items() if info["role"] == "contribution"}
    found = {}
    sentences = [(section, sentence, page) for _, _, _, section, sentence, page in quotable_sentences(paper)] if getattr(paper, "paragraphs", None) else []
    plain = [sentence for _, sentence, _ in sentences]
    skip |= {name for name in roles if name in registry and _defined(registry[name], plain)}  # a concept the paper defines is taught, not presupposed
    taught = {name for name in roles if name in registry and sum(1 for section, sentence, _ in sentences if section_role(section) == "instructional" and _pattern(registry[name]).search(sentence)) >= TAUGHT_SENTENCES}
    skip |= taught  # one the paper works through in its Background or Method sections (the coverage rule's own sign of teaching) is covered by the paper, not brought by the reader
    for section, sentence, page in sentences:
        if section_role(section) == "related":
            continue
        for cue in PRESUPPOSE_CUE.finditer(sentence):
            if (own := CUE.search(sentence)) and own.start() < cue.start():  # "We study a model built on X": the sentence describes what the paper itself proposes or studies, and X is a part of that description
                continue
            for name in roles:
                if name in skip or name in found or name not in registry:
                    continue
                match = _pattern(registry[name]).search(sentence, cue.end())
                if match and len(sentence[cue.end():match.start()].split()) <= MAX_CUE_GAP and not re.search(r"[.;]", sentence[cue.end():match.start()]):
                    found[name] = {"name": name, "via": "cue", "evidence": {"sentence": sentence, "page_number": page, "section": section, "why": "the paper says it is based on, builds on or follows it"}}
    for edge in presupposed_edges():
        user = roles.get(edge["concept"])
        if user is None or user["role"] == "incidental":
            continue
        for name in edge["presupposes"]:
            if name in skip or name in found or name not in roles or name not in registry or roles[name]["mentions"] < GRAPH_MIN_MENTIONS or roles[name].get("sections", GRAPH_MIN_SECTIONS) < GRAPH_MIN_SECTIONS:
                continue
            found[name] = {"name": name, "via": "graph", "evidence": {"path": [edge["concept"], name], "rationale": edge["rationale"], "mentions": roles[name]["mentions"]}}
    return list(found.values())
