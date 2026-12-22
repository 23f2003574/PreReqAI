"""A prerequisite reading list from the paper's own citations: the cited works worth reading first, why, and which concepts they support.

Everything comes from the paper: how often a reference is cited in the text (the bibliography itself is not counted), in which sections (a citation in
the Introduction or Background counts most, in Method or another instructional section next, in Related Work, Experiments or elsewhere least), and which
detected concepts the citing sentences mention. Titles, authors and years are those the reference parser found, and an identifier (arXiv id or DOI) is only
one that appears in the reference text; a reference without one is listed as unresolved, with its text as written, and nothing is looked up or guessed. Nothing
is downloaded here: the list carries a `source` (the arXiv id or DOI) the learner can send to the analyze endpoint to read that paper next."""
from typing import Any
import re

from backend.concepts.concept_registry import ConceptRegistry
from backend.evidence import _pattern
from backend.sentences import split_sentences
from backend.ingestion.research_source_detector import ARXIV_ID_PATTERN, ARXIV_PATTERN, DOI_PATTERN
from backend.parsing.citation_extractor import CITATION_PATTERN, reference_numbers
from backend.prerequisites.missing_prerequisite_analyzer import section_role

_FOUNDATION = ("introduction", "background", "preliminar", "notation", "motivation", "overview", "problem")
_NUMBERING = re.compile(r"^(?:\d+(?:\.\d+)*\.?|[ivx]+\.)\s*")
MAX_ITEMS = 10
WEIGHT_FOUNDATION, WEIGHT_INSTRUCTIONAL, WEIGHT_OTHER = 3.0, 2.0, 1.0
WEIGHT_PLANNED = 4.0  # per prerequisite of the learner's plan that the citing sentences name: worth more than one Introduction citation (23 Dec 2026)


def section_weight(title):
    """How much one citation in this section says that the work is foundational."""
    name = " ".join((title or "").lower().split())
    name = _NUMBERING.sub("", name)
    if name.startswith(_FOUNDATION):
        return WEIGHT_FOUNDATION
    return WEIGHT_INSTRUCTIONAL if section_role(title) == "instructional" else WEIGHT_OTHER


def identifiers(text):
    """(arXiv id or None, DOI or None) written in a reference's text."""
    arxiv = ARXIV_PATTERN.search(text) or ARXIV_ID_PATTERN.search(text)
    doi = DOI_PATTERN.search(text)
    return (arxiv.group(1) if arxiv else None, doi.group(1).rstrip(".,;)") if doi else None)


def build_reading_list(paper, limit=MAX_ITEMS, planned=None, known=()):
    """[{rank, reference_number, title, authors, year, reference, arxiv_id, doi, source, status, score, citations, sections, concepts, reason}]: the cited works
    most worth reading first, most important first (ties by more supported concepts, then reference number: the order is deterministic). `status` is "resolvable" (an
    identifier is in the reference) or "unresolved". A paper without citations or references gives [].
    `planned` (the prerequisites still in the learner's plan) and `known` (those the learner has studied or knows) make it the learner's list: a work whose citing sentences name a planned prerequisite gains
    WEIGHT_PLANNED for each, and lists it under `prerequisites`; a known one gains nothing. With neither, the list is the paper's own, as before."""
    known_set = {name.lower() for name in known or ()}
    planned_names = [name for name in dict.fromkeys(planned or ()) if name.lower() not in known_set]
    references = {item.reference_number: item.raw_text for item in getattr(paper, "references", []) or []}
    related = {item.reference_number: item for item in getattr(paper, "related_papers", []) or []}
    registry = {c.name: c for c in ConceptRegistry().all()}
    detected = [c.name for c in getattr(paper, "concepts", []) or [] if c.name in registry]
    detected += [name for name in planned_names if name in registry and name not in detected]  # a planned prerequisite the paper names without detecting it is still looked for
    cited: dict[str, Any] = {}  # reference number -> {"score", "count", "sections": {title: n}, "concepts": {name: n}}
    for citation in getattr(paper, "citations", []) or []:
        if citation.reference_number not in references:
            continue  # a number the bibliography does not have is not a work that can be listed
        entry = cited.setdefault(citation.reference_number, {"score": 0.0, "count": 0, "sections": {}, "concepts": {}})
        entry["score"] += section_weight(citation.section)
        entry["count"] += 1
        title = (citation.section or "").strip() or "untitled section"
        entry["sections"][title] = entry["sections"].get(title, 0) + 1
        for sentence in split_sentences(citation.context or ""):  # the sentences of the citing paragraph that carry this very citation
            if any(citation.reference_number in reference_numbers(match.group(1)) for match in CITATION_PATTERN.finditer(sentence)):
                for name in detected:
                    if _pattern(registry[name]).search(sentence):
                        entry["concepts"][name] = entry["concepts"].get(name, 0) + 1
    planned_set = set(planned_names)
    for entry in cited.values():
        entry["prerequisites"] = sorted(name for name in entry["concepts"] if name in planned_set)
        entry["score"] += WEIGHT_PLANNED * len(entry["prerequisites"])
    ranked = sorted(cited.items(), key=lambda item: (-item[1]["score"], -len(item[1]["concepts"]), item[0]))
    result = []
    for rank, (number, entry) in enumerate(ranked[:limit], start=1):
        text = " ".join(references[number].split())
        arxiv_id, doi = identifiers(text)
        info = related.get(number)
        found = " and ".join(f"{count} in {title}" for title, count in sorted(entry["sections"].items(), key=lambda pair: (-pair[1], pair[0]))[:3])
        concepts = sorted(entry["concepts"], key=lambda name: (-entry["concepts"][name], name))
        result.append({
            "rank": rank, "reference_number": number, "title": (info.title if info and info.title and info.title != references[number] else None),
            "authors": list(info.authors) if info else [], "year": info.year if info else None, "reference": text[:400], "arxiv_id": arxiv_id, "doi": doi,
            "source": f"arXiv:{arxiv_id}" if arxiv_id else doi, "status": "resolvable" if (arxiv_id or doi) else "unresolved",
            "score": entry["score"], "citations": entry["count"], "sections": entry["sections"], "concepts": concepts, "prerequisites": entry["prerequisites"],
            "reason": f"Cited {entry['count']} time{'s' if entry['count'] != 1 else ''} ({found})"
                      + (f"; it is cited where the paper uses {', '.join(entry['prerequisites'][:4])}, which {'is' if len(entry['prerequisites']) == 1 else 'are'} in your plan" if entry["prerequisites"] else "")
                      + (f"; the citing sentences mention {', '.join(concepts[:4])}." if concepts else "; no detected concept is named in the citing sentences.")
                      + ("" if arxiv_id or doi else " No arXiv id or DOI is written in the reference, so it cannot be opened from here."),
        })
    return result


def describe_reference(paper, number):
    """The bibliography entry `number` as one line from what the paper's parser found: authors (the first three, then "et al."), the title in quotation marks and the year, or the reference as written when
    no title was parsed; None when the paper's bibliography has no such number. Nothing is looked up or guessed."""
    entry = next((item for item in getattr(paper, "references", []) or [] if item.reference_number == number), None)
    if entry is None:
        return None
    info = next((item for item in getattr(paper, "related_papers", []) or [] if item.reference_number == number), None)
    raw = " ".join(entry.raw_text.split())
    title = info.title if info and info.title and info.title != entry.raw_text else None
    if not title or info is None:
        return raw[:260]
    authors = list(info.authors)
    names = ", ".join(authors[:3]) + (" et al." if len(authors) > 3 else "")
    return f"{names + ', ' if names else ''}“{title}”" + (f" ({info.year})" if info.year else "")


def marker_numbers(sentence):
    """The reference numbers a sentence cites with bracketed markers ("[5]", "[32, 23]", "[1-3]"), in order, none repeated."""
    found: list[int] = []
    for match in CITATION_PATTERN.finditer(sentence):
        found += [n for n in reference_numbers(match.group(1)) if n not in found]
    return found


def resolve_markers(paper, sentences):
    """One line that says what the citation markers of `sentences` refer to, from the paper's parsed bibliography: "[5] R. A. Bradley, M. E. Terry, “Rank analysis ...” (1952); [47] ...". A number the bibliography does not hold is
    reported as unresolved instead of being given a reference; "" when the sentences cite nothing."""
    numbers: list[int] = []
    for sentence in sentences:
        numbers += [n for n in marker_numbers(sentence) if n not in numbers]
    if not numbers:
        return ""
    parts = []
    for number in numbers[:8]:
        described = describe_reference(paper, number)
        parts.append(f"[{number}] {described}" if described else f"[{number}] is not in this paper's parsed bibliography, so I cannot say what it refers to")
    return "; ".join(parts) + (f"; and {len(numbers) - 8} more" if len(numbers) > 8 else "")


_CALLED_BY = r"(?:\s+(?:model|models|algorithm|algorithms|method|approach|loss|objective|framework))?"


def who_introduced(paper, subject):
    """(sentence, page, numbers) of the paper's own sentence that cites a work right beside `subject` ("the Bradley-Terry (BT) [5] model", "proximal policy optimization (PPO; [39])", "PPO [39]"): the mention with the
    fewest characters between the name and its marker, earliest in the paper on a tie; None when no sentence has one. The bibliography then says which work the marker is."""
    from backend.evidence import quotable_sentences

    words = subject.split()
    names = [" ".join(words), *(["".join(w[0] for w in words).upper()] if len(words) > 1 else [])]  # "Proximal Policy Optimization" is also written "PPO"
    pattern = re.compile("|".join(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9\-]){_CALLED_BY}(?:\s*\([A-Za-z0-9 \-]{{1,12}})?\s*[;,)]?\s*(\[[\d,\s\-\u2013]+\])" for name in names), re.IGNORECASE)
    best = None
    for order, (_, _, _, _, sentence, page) in enumerate(quotable_sentences(paper)):
        for match in pattern.finditer(sentence):
            group = next(i for i in range(1, pattern.groups + 1) if match.group(i))
            numbers = marker_numbers(match.group(group))
            if numbers:
                key = (match.start(group) - match.start(), order)
                if best is None or key < best[0]:
                    best = (key, sentence, page, numbers)
    return None if best is None else (best[1], best[2], best[3])
