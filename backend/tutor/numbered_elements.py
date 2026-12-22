"""Questions that point at a numbered part of the paper: "What does Figure 2 show?", "Explain Table 3", "What is in section 5.2?", "Summarize Appendix C".

The number is looked up exactly: a figure or table by the label of its extracted caption, a section by the number its heading carries. What is returned is the paper's own text (the caption and the
sentences that refer to the figure or table; the section's opening sentences) with its page. A number the paper does not have is said to be missing and is never replaced by a similar one. A question that
asks for something specific ("What is the win rate in Table 1?") is left to the passage search, unless the number does not exist."""
import re
from dataclasses import dataclass, field

_NUMBER = r"(?:[A-Z]\.?)?\d+(?:\.\d+)*|(?!I\s+[a-z])[IVX]+|[A-HJ-Z](?![a-z])"  # 2, 5.2, A.1, IV, C; not the pronoun in "the section I should read"
_ELEMENT = re.compile(rf"\b(?P<kind>[Ff]ig(?:ure)?s?|FIG(?:URE)?S?|[Tt]ab(?:le)?s?|TAB(?:LE)?S?|[Ss]ec(?:tion|t)?s?|SECTIONS?|[Aa]ppendi(?:x|ces))\b\.?\s*(?:no\.?\s*|number\s+|#\s*)?"
                      rf"(?P<numbers>\(?(?:{_NUMBER})[a-z]?\b\)?(?:\s*(?:,|and|&|or|vs\.?|versus|with)\s*\(?(?:{_NUMBER})[a-z]?\b(?!\s*\w+ing\b)\)?)*)")
_ONE = re.compile(rf"({_NUMBER})[a-z]?\b")
_LOWER_APPENDIX = re.compile(r"\b(appendix)\s+([a-z](?:\.\d+)*)\b", re.IGNORECASE)
_ELSEWHERE = re.compile(r"^\s*(?:of|in|from)\s+(?!(?:this|the|our|your)\s+(?:paper|article|study|work|manuscript|document|appendix)\b)(?!it\b)\S")  # "Table 3 of the GPT-4 report", "Figure 2 in [12]": another work's
_GENERIC = frozenset("""a about and appear appears are can caption compare compares contain contains contents content could cover covers covered depict depicts describe describes demonstrate demonstrates detail details discuss
discusses display displays do does explain find for from give have has i illustrate illustrates in inside interpret is it its main me mean means meaning of on our paper part plot please point present presented presents quote read report
reports represent represents say says see show showing shown shows state states study subsection summarise summarize summary talk talks tell text that the there this to title understand us walk through what whats what's which
would you your content's say's s how should be described happens happening here up with between difference article""".split())
_CAPTION = re.compile(r"(?:Figure|Fig\.|Table)\s*[A-Z]?\.?\d+\s*[:.|]")
_WORDS = {"figure": "Figure", "table": "Table", "section": "section"}
MAX_ELEMENTS, MAX_MENTIONS, MAX_PARAGRAPHS = 3, 2, 3


@dataclass
class Found:
    """What the paper has for one numbered element: the passages to quote ([{section, page_number, sentence}]) and a sentence of the tutor's own (an introduction, or that the number does not exist)."""

    note: str
    passages: list = field(default_factory=list)


def _kind(word):
    word = word.lower()
    return "figure" if word.startswith("fig") else "table" if word.startswith("tab") else "section"


def asked_elements(question):
    """([(kind, number)], specific): the numbered parts of this paper a question names, and whether it also asks for something particular beyond them."""
    question = _LOWER_APPENDIX.sub(lambda m: f"{m.group(1)} {m.group(2).upper()}", " ".join(str(question).split()))
    found, rest, position = [], [], 0
    for match in _ELEMENT.finditer(question):
        if _ELSEWHERE.match(question[match.end():]):
            return [], False
        rest.append(question[position:match.start()])
        position = match.end()
        found += [(_kind(match.group("kind")), number) for number in _ONE.findall(match.group("numbers"))]
    rest.append(question[position:])
    left = [word for word in re.findall(r"[a-z0-9'\-]+", " ".join(rest).lower().replace("\u2019", "'")) if word not in _GENERIC]
    return list(dict.fromkeys(found)), bool(left)


def _same(label, number):
    return str(label or "").strip().rstrip(".:").upper() == number.upper()


def _paragraphs(paper):
    return [p for p in getattr(paper, "paragraphs", None) or [] if str(getattr(p, "content", "") or "").strip()]


def _clean(sentences):
    """The sentences that are running text: a caption, a chart's axis numbers or the tail of a sentence cut at an abbreviation, which extraction leaves among a section's paragraphs, is not what the section says."""
    return [s for s in sentences if re.match(r"[A-Z\u2022\u201c\"(]", s) and not _CAPTION.match(s) and sum(any(c.isdigit() for c in w) for w in s.split()) <= len(s.split()) / 3]


def _mentions(paper, kind, number, caption):
    """The body sentences that refer to a figure or table by its number, first the ones that open with it."""
    from backend.sentences import split_sentences

    word = r"(?:Figures?|Figs?\.?)" if kind == "figure" else r"(?:Tables?|Tabs?\.?)"
    refers = re.compile(rf"\b{word}\s*(?:[A-Z]?\.?\d+[a-z]?\s*(?:,|and|&)\s*)*{re.escape(number)}(?![\d]|\.\d)", re.IGNORECASE)
    rows, seen = [], " ".join(str(caption or "").split())
    for paragraph in _paragraphs(paper):
        if str(paragraph.section_title).lower() == "references":
            continue
        for sentence in split_sentences(" ".join(paragraph.content.split())):
            if refers.search(sentence) and sentence not in seen and not re.search(rf"{word}\s*{re.escape(number)}\s*[:|]", sentence, re.IGNORECASE):
                rows.append({"section": paragraph.section_title, "page_number": paragraph.page_number, "sentence": sentence})
    rows.sort(key=lambda row: not re.match(word, row["sentence"], re.IGNORECASE))
    return rows[:MAX_MENTIONS]


def _numbered_item(paper, kind, number):
    items = [item for item in getattr(paper, "figures" if kind == "figure" else "tables", None) or [] if str(getattr(item, "label", "") or "").strip()]
    matching = [item for item in items if _same(item.label, number)]
    item = next((i for i in matching if str(getattr(i, "caption", "") or "").strip()), matching[0] if matching else None)
    caption = " ".join(str(getattr(item, "caption", "") or "").split()) if item else ""
    mentions = _mentions(paper, kind, number, caption)
    name = f"{_WORDS[kind]} {number}"
    if item is not None and caption:
        return Found(f"{name} is on page {item.page_number}. Its caption" + (" and what the paper says about it" if mentions else "") + ":",
                     [{"section": f"caption of {name}", "page_number": item.page_number, "sentence": caption}, *mentions])
    if mentions:
        return Found(f"I could not read a caption for {name}, but the paper refers to it:", mentions)
    if item is not None:
        return Found(f"{name} is on page {item.page_number}, but I could not read its caption and no sentence refers to it, so I will not guess what it shows.")
    labels = list(dict.fromkeys(str(i.label) for i in items))
    more = ", \u2026" if len(labels) > 30 else ""
    listed = f" The {kind}s I found are: {', '.join(labels[:30])}{more}." if labels else f" I found no numbered {kind}s in it."
    return Found(f"This paper has no {name} that I can find, so I will not guess.{listed}")


def _number_of(title):
    match = re.match(rf"^(?:Section\s+|Appendix\s+)?({_NUMBER})\.?(?:[\s:]|$)", str(title or ""))
    return match.group(1) if match else ""


def _numbered_section(paper, number):
    from backend.sentences import split_sentences

    paragraphs = _paragraphs(paper)
    titles = list(dict.fromkeys([str(s.title) for s in getattr(paper, "sections", None) or []] + [str(p.section_title) for p in paragraphs]))
    numbered: dict[str, str] = {}
    for title in titles:
        if _number_of(title):
            numbered.setdefault(_number_of(title).upper(), title)
    title = numbered.get(number.upper(), "")
    if not title:
        main = [t for n, t in numbered.items() if "." not in n]
        return Found(f"This paper has no section {number} that I can find, so I will not guess." + (f" Its numbered sections are: {'; '.join(main[:20])}." if main else " Its sections are not numbered."))
    passages = []
    for paragraph in [p for p in paragraphs if p.section_title == title and _clean(split_sentences(" ".join(p.content.split())))][:MAX_PARAGRAPHS]:
        passages += [{"section": title, "page_number": paragraph.page_number, "sentence": sentence} for sentence in _clean(split_sentences(" ".join(paragraph.content.split())))[:2]]
    below = [t for n, t in numbered.items() if n.startswith(number.upper() + ".") and n.count(".") == number.count(".") + 1]
    parts = f" Its subsections are: {'; '.join(below)}." if below else ""
    if not passages:
        return Found(f"Section \u201c{title}\u201d has no text of its own that I could read." + parts)
    return Found(f"Section \u201c{title}\u201d begins:" if not parts else f"Section \u201c{title}\u201d begins as follows.{parts}", passages)


def look_up(paper, question):
    """[Found] for the numbered figures, tables and sections a question asks about, or [] when it names none or asks for something more particular of parts that exist."""
    asked, specific = asked_elements(question)
    if not asked or not (_paragraphs(paper) or getattr(paper, "figures", None) or getattr(paper, "tables", None)):
        return []
    found = [_numbered_section(paper, number) if kind == "section" else _numbered_item(paper, kind, number) for kind, number in asked[:MAX_ELEMENTS]]
    if specific:  # "What is the win rate in Table 1?": the passage search looks for it, but there is nothing to look for in a table the paper does not have
        found = [one for one in found if not one.passages and "so I will not guess." in one.note]
    return found
