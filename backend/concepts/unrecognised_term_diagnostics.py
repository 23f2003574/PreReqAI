from typing import Any
import re
import unicodedata

# "Graph Isomorphism Network (GIN)": a Title-Case phrase of 2-5 words followed by its parenthesised acronym. Authors define
# technical terms this way, so it is a far less noisy signal than capitalised words (which also open sentences and name people).
_DEFINITION = re.compile(r"\b((?:[A-Z][a-z]+[ -]){1,4}[A-Z][a-z]+)\s*\(([A-Z][A-Za-z]{1,7}s?)\)")


def _concept_of(words, known):
    """The registry concept a defined phrase stands for, or None: the phrase (as the abbreviation aligns it, or as written) is one of the concept's terms, a word-for-word part of one ("Bradley-Terry" of
    "Bradley-Terry Model"), or ends in one of its terms of two or more words ("Models Finetuned Preference Model" ends in the alias "preference model")."""
    from .candidate_terms import _norm

    for phrase in words:
        padded = f" {_norm(' '.join(phrase))} "
        if len(padded.split()) < 2 and padded.strip() not in known:
            continue
        for term, concept in known.items():
            if padded.strip() == term or (" " in term and padded in f" {term} " and len(padded.split()) >= 2) or (" " in term and padded.endswith(f" {term} ")):
                return concept
    return None


def definitions(text, registry):
    """[(aligned phrase, acronym, concept name or None)] for each "Phrase Words (ACR)" definition of the paper whose parenthesis abbreviates the phrase, in order of first appearance. The concept is the registry concept the phrase
    stands for, if it stands for one: the paper then uses its own acronym for a concept the registry knows, and later uses of the acronym are mentions of that concept."""
    from .candidate_terms import _aligned, _norm

    text = unicodedata.normalize("NFKC", text).replace("\u00ad", "")
    known: dict[str, Any] = {}
    for concept in registry.all():
        for term in (concept.name, *concept.aliases):
            known.setdefault(_norm(term), concept.name)
    found, seen = [], set()
    for match in _DEFINITION.finditer(re.sub(r"\s+", " ", text)):
        phrase, acronym = match.group(1), match.group(2)
        if not re.fullmatch(r"[A-Z]{2,8}s?", acronym):
            continue
        initials = "".join(word[0] for word in re.split(r"[ -]", phrase))
        if not initials.endswith(acronym.rstrip("s")[-2:]) and acronym.rstrip("s") not in initials:
            continue  # the parenthesis does not abbreviate the phrase ("Figure Three (SOTA)")
        words = phrase.split(" ")
        aligned = _aligned(words, acronym)
        concept = _concept_of([aligned, words], known)
        key = (" ".join(aligned), acronym)
        if key not in seen:
            seen.add(key)
            found.append((key[0], acronym, concept))
    return found


def local_acronyms(text, registry):
    """{acronym: concept name} for the paper's own abbreviations of registry concepts ("Bradley-Terry (BT)" for Bradley-Terry Model), except an acronym that is already a term of some concept."""
    terms = {term.lower() for concept in registry.all() for term in (concept.name, *concept.aliases)}
    return {acronym.rstrip("s"): concept for _, acronym, concept in definitions(text, registry) if concept and acronym.lower() not in terms and acronym.rstrip("s").lower() not in terms}


def find_unrecognised_terms(text, registry):
    """Diagnostic only: phrases a paper defines with an acronym ("Phrase Words (ACR)") that the registry does not know, neither by phrase, nor by acronym, nor as a part of one of its terms: a phrase that stands for a registry
    concept is that concept (see `local_acronyms`), and a phrase that is a clause fragment is no term. The phrase is cut to the words the abbreviation stands for. Returns "Phrase Words (ACR)" strings in order of first appearance,
    without duplicates. It never turns a candidate into a detected concept."""
    from .candidate_terms import _usable

    known = {term.lower() for concept in registry.all() for term in (concept.name, *concept.aliases)}
    found = []
    for phrase, acronym, concept in definitions(text, registry):
        if concept or phrase.lower() in known or acronym.lower() in known or acronym.rstrip("s").lower() in known or not _usable(phrase):
            continue
        candidate = f"{phrase} ({acronym})"
        if candidate not in found:
            found.append(candidate)
    return found
