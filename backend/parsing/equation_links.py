"""Where the paper itself talks about each equation, and what its symbols mean, with exact quotations.

* references: the sentences that cite the equation by its number ("Eq. 5", "Eqs. (5) and (6)", "equation 7"), found among the paper's quotable sentences, each with its section and page.
* introduction: the sentence that leads into the equation (the last sentence of its section's text before the display), when the equation carries no reference.
* symbols: definitions written as "where X denotes / is / represents ...", "with X the ..." in a sentence near the equation (its own section, the display's page), each a verbatim part of that sentence.
Every sentence is an exact part of the text of the page it cites (a quotation); nothing is paraphrased. Concepts are those the registry finds in the cited sentences."""
from typing import Any
import re

from backend.evidence import quotable_sentences

_EQ = re.compile(r"\b(?:eqs?\.?|equations?)\s*\(?\s*(\d{1,3}(?:\.\d+)?)\)?(?:\s*(?:,|and|&|-|–|to)\s*\(?\s*(\d{1,3}(?:\.\d+)?)\)?)*", re.IGNORECASE)
_NUMBERS = re.compile(r"\d{1,3}(?:\.\d+)?")
_SYMBOL = r"(?:[A-Za-zΑ-ω][\w∗′ˆθπ]*(?:\([^()]{0,24}\)[\w′]{0,3})?)"  # "G(x)i": a subscript may follow the argument
_DEFINES = re.compile(rf"(?:\bwhere\b|\bwith\b|\b[Hh]ere,?)\s+(?P<first>{_SYMBOL})\s+(?:denotes?|is|are|represents?|stands? for|refers? to|being)\s+(?P<meaning>[^.;]{{3,120}})|(?:,|;|\band\b)\s+(?P<next>{_SYMBOL})\s+(?:denotes?|is|are|represents?|stands? for)\s+(?P<more>[^,.;]{{3,80}})")


_NEXT = re.compile(rf"(?:,|;|\band\b)\s+(?P<next>{_SYMBOL})\s+(?:denotes?|is|are|represents?|stands? for)\s+(?P<more>[^,.;]{{3,80}})")
_PAIR = re.compile(rf"(?:\bwhere\b|\bwith\b|\b[Hh]ere,?)\s+(?P<a>{_SYMBOL})\s+and\s+(?P<b>{_SYMBOL})\s+(?:denotes?|are|represents?|stand for|refer to)\s+(?P<meaning>[^.;]{{3,160}}?),?\s+respectively")
_LONE = re.compile(rf"(?:^|(?<=[.;:]\s)|\bLet\s+)(?P<first>{_SYMBOL})\s+(?:denotes|is\s+defined\s+as|represents|stands\s+for)\s+(?P<meaning>[^.;]{{3,120}})")
_NOT_A_MEANING = re.compile(r"^(?:from|in|of|on|at|by|to|if|that|than|then|so|for|with|as|when|where|which)\b", re.IGNORECASE)


def _split_pair(meaning):
    """The two meanings of "A and B denote M respectively": "the preferred and dispreferred completion amongst (y1, y2)" -> ("the preferred completion amongst (y1, y2)", "the dispreferred
    completion amongst (y1, y2)") when two modifiers share one head noun, else the two noun phrases either side of "and"; None when the meaning does not split in two."""
    shared = re.match(r"^(?P<det>(?:the|a|an)\s+)?(?P<x>[\w-]+)\s+and\s+(?P<y>[\w-]+)\s+(?P<rest>\S.*)$", meaning)
    if shared:
        det = shared["det"] or ""
        return f"{det}{shared['x']} {shared['rest']}", f"{det}{shared['y']} {shared['rest']}"
    parts = re.split(r"\s+and\s+", meaning)
    return (parts[0], parts[1]) if len(parts) == 2 else None


def definitions(sentence):
    """[(symbol, meaning)] the sentence defines, each meaning a verbatim part of it (or, for "A and B denote X and Y respectively", the part that belongs to each symbol). A meaning that
    starts with a preposition or conjunction ("from the same class if ...") or repeats its own symbol is a clause fragment, not a definition, and is left out."""
    found: list[Any] = []
    for match in _PAIR.finditer(sentence):
        pair = _split_pair(complete_meaning(sentence, *match.span("meaning")))
        if pair:
            found += [(match["a"], pair[0]), (match["b"], pair[1])]
    for match in _DEFINES.finditer(sentence):
        if match.group("first"):
            start, end = match.span("meaning")
            following = _NEXT.search(sentence, start, end)  # "G(x)i denotes A, and Ei(x) is B": A ends where the next definition starts
            found.append((match.group("first"), complete_meaning(sentence, start, following.start() if following else end)))
    for match in _NEXT.finditer(sentence):
        found.append((match.group("next"), complete_meaning(sentence, *match.span("more"))))
    for match in _LONE.finditer(sentence):
        found.append((match["first"], complete_meaning(sentence, *match.span("meaning"))))
    kept: list[Any] = []
    for symbol, meaning in found:
        if meaning and not _NOT_A_MEANING.match(meaning) and symbol not in meaning and not any(s == symbol for s, _ in kept):
            kept.append((symbol, meaning))
    return kept


def _flat(text):
    return " ".join(str(text).split())


def numbers_cited(sentence):
    """The equation numbers a sentence cites ("Eq. 5 and 6" -> {"5", "6"})."""
    found = set()
    for match in _EQ.finditer(sentence):
        found |= set(_NUMBERS.findall(match.group()))
    return found


def _lead_in(equation, pages, passage):
    """The sentence that leads into the display: the last sentence of the page text before the equation's first piece (within 400 characters), cut only at a sentence end and verbatim from the page."""
    from backend.sentences import split_sentences

    text = pages.get(getattr(equation, "page_number", None))
    anchor = _flat(getattr(equation, "anchor", "") or equation.expression)
    for key in (anchor, anchor[:14]):
        at = text.find(key) if text and key else -1
        if at > 0:
            before = text[max(0, at - 400):at].strip()
            sentences = [s for s in split_sentences(before) if len(s) >= 25]
            if sentences and sentences[-1] in text:
                return passage(equation.section, sentences[-1], equation.page_number)
    return None


TRAILING = re.compile(r"[\s,;:]+(?:respectively|resp\.|and|or)?\s*$", re.IGNORECASE)


def complete_meaning(sentence, start, end):
    """A symbol's meaning as the sentence words it: the matched text, extended to the bracket that closes one it left open ("amongst (y1, y2)") when the sentence closes it within 60 characters, and otherwise cut back to before the unclosed bracket, never
    ending on a dangling comma or "respectively". Only text of the sentence: nothing is added."""
    meaning = sentence[start:end]
    opened = meaning.count("(") - meaning.count(")")
    if opened > 0:
        for index in range(end, min(len(sentence), end + 60)):
            opened += (sentence[index] == "(") - (sentence[index] == ")")
            if opened == 0:
                meaning = sentence[start:index + 1]
                break
        else:
            meaning = meaning[:meaning.rindex("(")]
    return _flat(TRAILING.sub("", meaning)).strip()


def link(paper):
    """{equation_id: {"references": [...], "introduction": {...} or None, "symbols": [...]}} for the paper's equations; every entry is a passage {sentence, page_number, section, concepts}."""
    if not getattr(paper, "equations", None) or not getattr(paper, "paragraphs", None):
        return {}
    from backend.tutor.grounding import named_concepts

    names = [c.name for c in getattr(paper, "concepts", []) or []]
    pages = {page.page_number: _flat(page.text) for page in getattr(paper, "pages", []) or []}
    sentences = [(section, _flat(sentence), page) for _, _, _, section, sentence, page in quotable_sentences(paper)]

    def passage(section, sentence, page, **extra):
        return {"sentence": sentence, "page_number": page, "section": section, "concepts": named_concepts(names, sentence), **extra}

    def exact(sentence, page):
        return page is None or page not in pages or sentence in pages[page]

    cited: dict[str, Any] = {}
    for section, sentence, page in sentences:
        for number in numbers_cited(sentence):
            cited.setdefault(number, []).append((section, sentence, page))
    result = {}
    for equation in paper.equations:
        tag = str(getattr(equation, "tag", "") or "")
        references = [passage(s, t, p) for s, t, p in cited.get(tag, []) if exact(t, p)][:3] if tag else []
        symbols: list[Any] = []
        intro = None
        near = [(s, t, p) for s, t, p in sentences if s == equation.section and (p is None or equation.page_number is None or abs(p - equation.page_number) <= 1)]
        for section, sentence, page in near:
            for first, meaning in definitions(sentence):
                if first in _flat(equation.expression) and exact(sentence, page) and not any(item["symbol"] == first for item in symbols):
                    symbols.append({"symbol": first, "meaning": meaning, "sentence": sentence, "page_number": page, "section": section})
        if not references:
            intro = _lead_in(equation, pages, passage)
        result[equation.equation_id] = {"references": references, "introduction": intro, "symbols": symbols[:6]}
    return result


def glossary(links):
    """The paper's symbol glossary: [{symbol, meaning, sentence, page_number, section, equations}] over all equations, one entry per symbol and meaning."""
    seen: dict[Any, Any] = {}
    for equation_id, found in sorted(links.items()):
        for item in found["symbols"]:
            key = (item["symbol"], item["meaning"])
            entry = seen.setdefault(key, {**item, "equations": []})
            entry["equations"].append(equation_id)
    return list(seen.values())


_ROLE = r"(?:parameters?|hyper-?parameters?|coefficients?|weights?|penalty|temperature)"
_EXPLAINS = re.compile(rf"(?:\b(?:scaled|controlled|weighted|governed|determined|regulari[sz]ed|set|tuned)\s+by\s+|\b{_ROLE}\s+(?:called\s+|named\s+)?|\b(?:strength|weight)\s+of\s+[^,.;]{{0,30}}\bby\s+)(?P<symbol>[α-ωΑ-Ω])(?![\w])|(?<![\w])(?P<lead>[α-ωΑ-Ω])\s+(?:controls?|determines?|scales?|weights?|governs?|regulates?)\b", re.IGNORECASE)


WORD_WINDOW, ACRONYM_WINDOW = 6, 20  # words after the symbol that explain it, and how far an acronym (KL, PPO) may be and still be said of it


def symbol_glossary(sentences):
    """{symbol: [text, ...]} of what the paper itself says each Greek-letter symbol is: the meaning of every definition it writes ("where β is a parameter controlling the deviation from the base reference policy", see
    `definitions`), and, for every other sentence that explains the symbol by a role ("scaled by β", "the parameter β", "β controls"), the WORD_WINDOW words after the symbol
    and the acronyms within ACRONYM_WINDOW of it ("scaled by β, i.e, ... accounting for the strength of the KL constraint" gives KL). Only this paper's own sentences are read; no meaning
    comes from outside it, so a term the paper never puts beside a symbol is not linked to it."""
    found: dict[str, Any] = {}
    for sentence in sentences:
        for symbol, meaning in definitions(sentence):
            if re.fullmatch(r"[α-ωΑ-Ω]", symbol):
                found.setdefault(symbol, []).append(meaning)
        words = re.findall(r"[α-ωΑ-Ω]|[A-Za-z][A-Za-z\-]*", sentence)
        for match in _EXPLAINS.finditer(sentence):
            group = "symbol" if match.group("symbol") else "lead"
            symbol = match.group(group)
            before = len(re.findall(r"[α-ωΑ-Ω]|[A-Za-z][A-Za-z\-]*", sentence[:match.start(group)]))
            at = min(before, len(words) - 1)
            after = words[at + 1:at + 1 + WORD_WINDOW]
            acronyms = [w for w in words[max(0, at - ACRONYM_WINDOW):at + 1 + ACRONYM_WINDOW] if re.fullmatch(r"[A-Z]{2,5}", w)]
            found.setdefault(symbol, []).append(" ".join([*after, *acronyms]))
    return found
