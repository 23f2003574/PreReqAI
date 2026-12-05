"""One parser for a paper's own abbreviation definitions, shared by retrieval, the candidate-term finder and the concept diagnostics.

A definition is accepted only when the abbreviation's capital letters are the initials of the phrase it stands for (function words such as "of" and "from" may be skipped, hyphenated words count as several), so "the results (RL)" is no
definition. Supported: "Full Phrase (ABBR)", "ABBR (Full Phrase)", "Full Phrase (also known as ABBR)", "Full Phrase, also known as / abbreviated as / hereafter ABBR", plural abbreviations ("LLMs"), mixed case ("LoRA", "RoPE") and a
single hyphenated word ("Kullback-Leibler (KL)"). Definitions belong to the text they were read from: nothing is stored between calls, so one paper's definition can never reach another paper."""
from typing import Any
import re

FUNCTION_WORDS = frozenset({"of", "from", "for", "the", "and", "in", "on", "with", "to", "a", "an", "by", "via", "at"})
_WORD = r"[A-Za-z][\w'’-]*"
_ABBR = r"[A-Za-z][A-Za-z0-9]{1,9}"
_FORWARD = re.compile(rf"({_WORD}(?:\s+{_WORD}){{0,9}})\s*\(\s*({_ABBR})\s*\)")
_REVERSE = re.compile(rf"(?<![\w-])([A-Z][A-Za-z0-9]{{1,9}})\s*\(\s*({_WORD}(?:\s+{_WORD}){{1,9}})\s*\)")
_AKA_PAREN = re.compile(rf"({_WORD}(?:\s+{_WORD}){{0,9}})\s*\(\s*(?:also\s+|hereafter\s+|henceforth\s+)?(?:known\s+as|abbreviated(?:\s+as)?|referred\s+to\s+as|called|hereafter|a\.k\.a\.?)\s+[\"“]?({_ABBR})")
_AKA_COMMA = re.compile(rf"({_WORD}(?:\s+{_WORD}){{0,9}}),?\s+(?:also\s+)?(?:known\s+as|abbreviated(?:\s+as)?|referred\s+to\s+as|or\s+simply|hereafter|a\.k\.a\.?)\s+[\"“(]?({_ABBR})")


def letters_of(abbreviation):
    """The capital letters an abbreviation spells ("LoRA" -> "LRA", "LLMs" -> "LLM"); digits and lower-case letters are ignored."""
    return "".join(c for c in abbreviation if c.isupper())


def key_of(abbreviation):
    """The lower-case lookup key of an abbreviation: a plural "s" after capitals is dropped ("LLMs" -> "llm")."""
    plain = abbreviation[:-1] if abbreviation.endswith("s") and len(letters_of(abbreviation[:-1])) >= 2 and abbreviation[:-1].isupper() else abbreviation
    return plain.lower()


def align(words, abbreviation, min_words=1):
    """The shortest ending of `words` (at least `min_words`) whose word initials spell the abbreviation's capital letters, function words and hyphen parts allowed to be skipped; None when there is none."""
    letters = letters_of(abbreviation)
    if len(letters) < 2:
        return None
    for size in range(max(1, min_words), len(words) + 1):
        tail = words[-size:]
        parts = [part for word in tail for part in word.split("-") if part]
        if not parts or parts[0].lower() in FUNCTION_WORDS or parts[-1].lower() in FUNCTION_WORDS:
            continue
        spelled = lambda items: "".join(p.upper() if p.isupper() and len(p) > 1 else p[0].upper() for p in items)  # noqa: E731  (an all-capitals word such as "AI" spells all its letters)
        if spelled(parts) == letters or spelled(p for p in parts if p.lower() not in FUNCTION_WORDS) == letters:
            return tail
    return None


def find_definitions(sentences):
    """{key: {"abbreviation", "phrase", "form"}} for the definitions in `sentences` (strings); the first definition of an abbreviation in the text wins."""
    found: dict[str, Any] = {}

    def add(abbreviation, tail, form):
        if tail:
            found.setdefault(key_of(abbreviation), {"abbreviation": abbreviation, "phrase": " ".join(tail), "form": form})

    for sentence in sentences:
        text = " ".join(str(sentence).split())
        for match in _FORWARD.finditer(text):
            add(match.group(2), align(match.group(1).split(), match.group(2)), "forward")
        for match in _AKA_PAREN.finditer(text):
            add(match.group(2), align(match.group(1).split(), match.group(2)), "also_known_as")
        for match in _AKA_COMMA.finditer(text):
            add(match.group(2), align(match.group(1).split(), match.group(2)), "also_known_as")
        for match in _REVERSE.finditer(text):
            words = match.group(2).split()
            tail = align(words, match.group(1), min_words=len(words))
            add(match.group(1), tail if tail == words else None, "reverse")
    return found
