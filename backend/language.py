"""A cautious guess whether a paper's text is English, from the scripts of its letters and the share of very common English words.

PreReqAI's concept registry, section vocabulary and prerequisite rules are English. A paper in another language yields no concepts, which used to look like a finished analysis. `detect` returns a verdict only when the text is long enough
(MIN_LETTERS letters) to say anything; otherwise "unknown". It is a heuristic: it knows scripts and English function words, not languages, so it says "not English", never which language, and a mixed paper with enough English
is English."""
from typing import Any
import functools
import re
import unicodedata

MIN_LETTERS = 300
ENGLISH_SHARE_OK = 0.12  # English prose is about 0.25-0.40 function words; technical English with many symbols stays well above this, French or Spanish is near 0.03-0.08 of these English words
SCRIPT_SHARE_OTHER = 0.5  # a text whose letters are mostly of one non-Latin script is not English
WORDS = frozenset("the of and to in a is that for it as with was on are by this be or from at an which we our can not have has also these their been more than such".split())
_TOKEN = re.compile(r"[A-Za-z]+")


@functools.lru_cache(maxsize=65536)
def _script(char):
    name = unicodedata.name(char, "")
    for script in ("LATIN", "CJK", "HIRAGANA", "KATAKANA", "HANGUL", "CYRILLIC", "ARABIC", "HEBREW", "DEVANAGARI", "GREEK", "THAI"):
        if name.startswith(script) or f" {script} " in f" {name} ":
            return {"HIRAGANA": "CJK", "KATAKANA": "CJK"}.get(script, script).lower()
    return "other"


def detect(text):
    """{"language": "english"|"not_english"|"unknown", "dominant_script", "english_word_share", "letters", "reason"} for `text`."""
    letters = [c for c in text or "" if c.isalpha()]
    if len(letters) < MIN_LETTERS:
        return {"language": "unknown", "dominant_script": None, "english_word_share": None, "letters": len(letters), "reason": "too little text to tell"}
    counts: dict[str, Any] = {}
    for char in letters:
        script = _script(char)
        counts[script] = counts.get(script, 0) + 1
    script, number = max(counts.items(), key=lambda item: item[1])
    if script != "latin" and number / len(letters) >= SCRIPT_SHARE_OTHER:
        return {"language": "not_english", "dominant_script": script, "english_word_share": None, "letters": len(letters), "reason": f"most letters are {script}"}
    tokens = [t.lower() for t in _TOKEN.findall(text)]
    share = sum(t in WORDS for t in tokens) / len(tokens) if tokens else 0.0
    verdict = "english" if share >= ENGLISH_SHARE_OK else "not_english"
    return {"language": verdict, "dominant_script": script, "english_word_share": round(share, 3), "letters": len(letters),
            "reason": "common English words are frequent" if verdict == "english" else f"only {share:.0%} of the words are common English words"}
