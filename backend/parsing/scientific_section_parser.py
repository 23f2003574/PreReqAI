from typing import Any
import re

from backend.ingestion import RawDocument
from backend.models import Paper, PaperSection

from .layout_headings import body_size, layout_headings, shares_row


# An optional section number ("2", "3.1.", "IV.", "A.1") in front of a heading.
_NUMBER = r"(?:\d+(?:\.\d+)*\.?|[IVX]+\.|[A-Z](?:\.\d+)+\.?|[A-Z]\.?)[ \t]+"
_KNOWN = (
    rf"(?:{_NUMBER})?(?:Abstract|Introduction|Related Works?|Background|Preliminaries|Problem (?:Statement|Formulation|Setup)|"
    r"Method|Methods|Methodology|Approach|Model(?: Architecture)?|Overview|Experiments|Experimental (?:Setup|Results)|Evaluation|"
    r"Results(?: and Discussion)?|Analysis|Ablations?(?: Study| Studies)?|Discussion|Limitations|Broader Impacts?|Future Work|"
    r"Conclusions?(?: and Future Work)?|Acknowledge?ments?|References|Bibliography|Works Cited|Appendix|Appendices|Supplementary Material|"
    r"Notation|Datasets?|Implementation Details|Training(?: Details| Procedure| Setup)?|Experimental Details|Theoretical Analysis|"
    r"Theory|Proofs?|Ethics Statement|Reproducibility(?: Statement)?|"
    # common venue variants: NeurIPS's "Acknowledgments and Disclosure of Funding", "Conclusion and Discussion", a lettered appendix, ...
    r"(?:Reference|Literature Cited|Acknowledge?ments? and Disclosure of Funding|Conclusions? and Discussions?|Discussions? and Conclusions?|"
    r"Limitations and Future Work|Results and Analysis|Experiments and Results|Broader Impacts? Statement|"
    r"Appendix(?: [A-Z])?|Supplementary Materials?|"
    # more unnumbered headings seen in published papers (found by probing; each is a fixed phrase, so a sentence cannot match)
    r"Introduction and Motivation|Background and Related Work|Related Work and Background|Preliminaries and Notation|Notation and Preliminaries|"
    r"Main Results|Key Results|Qualitative Results|Quantitative Results|Hyperparameters|Evaluation Metrics|Experimental Setup and Results|"
    r"Training Objective|Overview of the Method|Ethical Considerations|Societal Impacts?|Code Availability|Data Availability|"
    r"Author Contributions|Competing Interests|Funding|Limitations and Broader Impacts?|Broader Impacts? and Limitations|"
    # more fixed phrases seen as unnumbered headings (the section-folding warning points at these)
    r"Motivation|Problem (?:Definition|Description)|Baselines?|Contributions|Architecture|Model Training|Case Stud(?:y|ies)|"
    r"Preliminary|Setup|Implementation|Qualitative Analysis|Error Analysis|Hyperparameter Settings|Task Description|"
    r"Problem Setting|Related Literature|Experimental Settings|Future Directions|"
    # academic variants found missing by probing (fixed phrases only)
    r"Experimental Evaluation|Empirical Evaluation|Discussion and Limitations|Limitations and Discussion|Concluding Remarks(?: and Future Work)?|"
    r"Materials and Methods|Methods and Materials|Proposed (?:Method|Approach)|Our Approach|Network Architecture|Evaluation Results))"
)
# A numbered, title-cased line such as "3.2 Scaled Dot-Product Attention": at most 8 words, no digits or sentence punctuation.
# A word of a title may carry digits when it is a name that does (a dataset, model or size: "CIFAR-10", "GPT-4", "ImageNet-1k", "7B"); a bare number is still not a title word, so a table row of figures is not a heading.
_WORD = r"(?:[A-Z][A-Za-z\-]*\d[A-Za-z0-9\-]*|\d+[A-Z][A-Za-z0-9\-]*|[A-Z][A-Za-z\-]*|of|and|the|for|in|to|with|a|an|on|via|by|from|as)"
_NUMBERED = rf"\d+(?:\.\d+)*\.?[ \t]+[A-Z][A-Za-z0-9\-]*(?:[ \t]+{_WORD}){{0,7}}"

# IEEE-style "II. PROPOSED METHOD": a roman numeral and an all-caps title (all caps keeps an author line like "I. Goodfellow" out of the headings).
_ROMAN_CAPS = r"[IVX]+\.[ \t]+[A-Z]{3,}(?:[ \t]+[A-Z][A-Z\-]*){0,7}"

# IEEE-style title-case "II. Proposed Method": a roman numeral and at least two title-case words (one word would also match an author
# line such as "I. Goodfellow"; "I. Goodfellow and Y. Bengio" fails on the dot after "Y").
_ROMAN_TITLE = rf"[IVX]+\.[ \t]+[A-Z][a-z]+(?:[ \t]+{_WORD}){{1,7}}"

# A named appendix such as "Appendix A: Proofs" or "Appendix B. Additional Experiments" (the title follows the same title-case rule).
_NAMED_APPENDIX = rf"Appendix(?:[ \t]+(?:[A-Z]|\d+)(?:\.\d+)*)?[ \t]*[:.\-\u2013\u2014][ \t]*[A-Z][A-Za-z\-]*(?:[ \t]+{_WORD}){{0,7}}"

# A lettered appendix section such as "A Proofs" or "B.1 Additional Results" (NeurIPS/ICML style, with no "Appendix" word). Only
# trusted after the References/Appendix heading: elsewhere "A Survey Of Methods" is as likely a wrapped title-case line. No dot
# follows the letter, so a reference author line such as "A. Vaswani" is not a heading.
_LETTERED_APPENDIX = re.compile(rf"^[A-Z](?:\.\d+)*[ \t]+[A-Z][A-Za-z\-]*(?:[ \t]+{_WORD}){{0,7}}[ \t]*$", re.MULTILINE)

_BACK_MATTER_HEADING = re.compile(r"(?i:references|bibliography|works cited|acknowledge?ments?|appendix|appendices|supplementary materials?)\b")

# An unrecognised heading hidden inside a section body: a short title-cased line (the _NUMBERED shape without the number, at least two
# words, no digits or sentence punctuation) that follows a line ending a sentence. A wrapped line never qualifies (the line before it
# does not end a sentence), and a lone capitalised word is too ambiguous to report.
_UNNUMBERED_TITLE = re.compile(rf"^[A-Z][A-Za-z\-]*(?:[ \t]+{_WORD}){{1,7}}$")
_SENTENCE_END = re.compile(r"[.!?]$")
_SKIPPED_TITLES = re.compile(r"(?i:front matter|full paper|references|bibliography|works cited|acknowledge?ments?)\b")

# A heading whose number the PDF printed on a line of its own ("A.4" then "Deriving the Gradient of the DPO Objective", DPO page 17; 23 Dec 2026). Only a dotted number (A.4, 3.2, 3.2.1)
# counts, so a page number, a bare count or an equation tag such as "(20)" never does, and only before a title-case line that is a heading title by itself. A number between two
# number-only lines is a table column, not a heading.
_LONE_NUMBER = re.compile(r"^(?:[A-Z]|\d+)(?:\.\d+)+\.?$")
_NUMBER_ONLY = re.compile(r"^[\(\[]?[-+]?\d+(?:[.,]\d+)*%?[\)\]]?$")
_LONE_TITLE = re.compile(rf"^[A-Z][A-Za-z\-]*(?:[ \t]+{_WORD}){{0,7}}$")


def join_split_numbers(text):
    """`text` with each heading number that stands alone on its line joined to the title on the next line by a space in place of the line break, so the length and every offset stay the same."""
    lines = text.split("\n")
    breaks, offset = [], 0
    for i in range(len(lines) - 1):
        offset += len(lines[i])  # the position of the line break after line i
        number, title = lines[i].strip(), lines[i + 1].strip()
        before = lines[i - 1].strip() if i else ""
        after = lines[i + 2].strip() if i + 2 < len(lines) else ""
        if _LONE_NUMBER.match(number) and _LONE_TITLE.match(title) and len(title.split()) >= 2 \
                and not (_NUMBER_ONLY.match(before) and not re.match(r"^\(\d+\)$", before)) and not _NUMBER_ONLY.match(after):  # not a column of numbers in a table
            breaks.append(offset)
        offset += 1
    if not breaks:
        return text
    chars = list(text)
    for at in breaks:
        chars[at] = " "
    return "".join(chars)


SECTION_PATTERN = re.compile(rf"^(?:(?i:{_KNOWN}):?|{_NUMBERED}|{_ROMAN_CAPS}|{_ROMAN_TITLE}|{_NAMED_APPENDIX})[ \t]*$", re.MULTILINE)

# An abstract whose text starts on the heading's line ("Abstract\u2014We study ...", "Abstract: ...", "Abstract \u2013 ..."). The separator is required, so prose
# that merely starts with the word ("Abstract algebra is ...") is not a heading.
_INLINE_ABSTRACT = re.compile(r"^(?P<title>(?i:abstract))[ \t]*[\u2014\u2013:][ \t]*(?=\S)", re.MULTILINE)


# A bibliography whose heading is missing, split across pages or not recognised ("Cited Literature") was filed under the section before it, and
# its titles ("Graph attention networks") were counted as the paper's own concepts. Without relying on a heading, the tail of a section is
# taken as references only when it is made of many entries that each start like one and carry a year, all the way to the section's end.
_ENTRY_START = re.compile(r"^[ \t]*(?:\[\d{1,3}\][ \t]*\S|\d{1,3}[.)][ \t]+[A-Z]|[A-Z][A-Za-z'\u2019\-]+,[ \t]+(?:[A-Z]\.[ \t]?){1,3})")
_ENTRY_YEAR = re.compile(r"\b(?:19|20)\d{2}[a-z]?\b|arXiv:\d{4}\.\d{4,5}")
MIN_REFERENCES = 5  # fewer entries than this is not evidence of a bibliography
MAX_ENTRY_CHARS = 500  # a longer "entry" is running text that merely starts like one


def _reference_block_start(content):
    """Offset in `content` where a trailing run of reference entries begins, or None. Every entry of the run (a line that starts like a
    reference plus the lines that continue it) must carry a year and be short, the run must reach the end of the text and hold at least
    MIN_REFERENCES entries; any other text after it, or an entry that fails the test, ends the run before it."""
    entries, offset = [], 0
    for line in content.splitlines(keepends=True):
        if _ENTRY_START.match(line):
            entries.append([offset, line])
        elif entries:
            entries[-1][1] += line
        offset += len(line)
    run = 0
    for _, text in reversed(entries):
        if not _ENTRY_YEAR.search(text) or len(text) > MAX_ENTRY_CHARS:
            break
        run += 1
    return entries[len(entries) - run][0] if run >= MIN_REFERENCES else None


def split_reference_blocks(sections):
    """The sections with every unlabelled trailing bibliography moved into its own "References" section, which the concept detector then
    leaves out like any labelled one. Sections already titled as back matter, and everything before the bibliography, are unchanged."""
    result = []
    for section in sections:
        start = None if _BACK_MATTER_HEADING.match(section.title.strip()) else _reference_block_start(section.content)
        if start is None:
            result.append(section)
            continue
        if section.content[:start].strip():
            result.append(PaperSection(title=section.title, content=section.content[:start].strip(), page_number=section.page_number, heading_source=section.heading_source))
        result.append(PaperSection(title="References", content=section.content[start:].strip(), page_number=section.page_number))
    return result


class _LayoutHeading:
    """A heading found by its typography, shaped like the regex match the parser uses for a heading found by its wording."""

    def __init__(self, start, end, title):
        self._start, self._end, self.title = start, end, title

    def start(self):
        return self._start

    def end(self):
        return self._end

    def group(self):
        return self.title

    def groupdict(self):
        return {"title": self.title}


MIN_TYPOGRAPHIC_HEADINGS = 3
_APPENDIX_TITLE = re.compile(r"^(?:[A-Z](?:\.\d+)*[ \t]+\S|Appendix\b)")
# Single words that start many table headers and captions ("Model", "Dataset", "Results"): as a heading they must also be set like one when the paper's typography says what headings look like.
_GENERIC_HEADINGS = frozenset("model models dataset datasets approach results setup method methods training evaluation analysis architecture implementation baseline baselines "
                              "overview theory notation contributions motivation preliminary funding ablation ablations results experiments discussion".split())
_NAME_LIST_ITEM = re.compile(r"^\d{1,3}\.[ \t]+[A-Z][\w'\u2019\-]+(?:[ \t]+[A-Z][\w'\u2019\-.]*){0,3}$")


def _layout_matches(document, text, matches, back):
    """(extra headings, text matches they replace): typographic headings the wording rules missed or only partly saw ("G Appendix: Full Prompts" where the wording rules took
    "Appendix: Full Prompts"), located in the document text. Not before the first recognised heading (title, authors), not in the back matter (except a lettered appendix), and each
    line of the text at most once."""
    found = layout_headings(document.pages)
    if not found:
        return [], set()
    starts, position = {}, 0
    for page in document.pages:
        starts[page.page_number] = (position, position + len(page.text))
        position += len(page.text) + 1
    taken = [(m.start(), m.end()) for m in matches]
    first = matches[0].start() if matches else None
    top_page1 = max((size for number, _, size, _ in found if number == document.pages[0].page_number), default=None)
    result = []
    used = set()
    replaced: set[Any] = set()
    for number, title, size, bold in found:
        if number not in starts:
            continue
        low, high = starts[number]
        pattern = re.compile(r"^[ \t]*" + r"\s+".join(map(re.escape, title.split())) + r"[ \t]*$", re.MULTILINE)
        match = next((m for m in pattern.finditer(text, low, high) if m.start() not in used), None)
        words = title.split()
        if match is None and len(words) >= 2 and re.fullmatch(r"\d+(?:\.\d+)*\.?", words[0]):
            # the text layer lost the section number of a heading set apart in the layout ("5 Routing analysis" read as "Routing analysis"): the title
            # without its number, alone on its line, is the same heading
            bare = re.compile(r"^[ \t]*" + r"\s+".join(map(re.escape, words[1:])) + r"[ \t]*$", re.MULTILINE)
            match = next((m for m in bare.finditer(text, low, high) if m.start() not in used), None)
        if match is None:
            continue
        if first is None and number == document.pages[0].page_number and size == top_page1:
            continue  # the paper's title
        if (first is not None and match.start() < first) or (back is not None and match.start() > back and not _APPENDIX_TITLE.match(title)):
            continue
        overlapping = [(a, b) for a, b in taken if a <= match.start() < b or match.start() <= a < match.end()]
        if overlapping:
            if len(overlapping) == 1 and overlapping[0] == (match.start(), match.end()) and re.sub(r"\s+", " ", match.group()).strip() == " ".join(title.split()):
                continue  # the wording rules saw exactly this heading: nothing to add
            if all(match.start() <= a and b <= match.end() for a, b in overlapping):
                replaced.update(a for a, _ in overlapping)  # the heading's own line says more than the wording rules took of it
            else:
                continue
        used.add(match.start())
        result.append(_LayoutHeading(match.start(), match.end(), title))
    return result, replaced


def _drop_name_lists(text, matches):
    """A numbered list of names ("1. Gordon Chi", "2. Virginia Adams": contributors, annotators) is not a run of sections: three or more numbered name lines in a row with no text
    between them are dropped."""
    drop = set()
    run: list[Any] = []
    for index, match in enumerate(matches):
        item = bool(_NAME_LIST_ITEM.match(match.group().strip()))
        nxt = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        gap = len(text[match.end():nxt].strip())
        if item and (not run or gap < 60 or run):
            run.append(index)
            if gap >= 60:  # the last name of the list is followed by text
                (drop.update(run) if len(run) >= 3 else None)
                run = []
            continue
        (drop.update(run) if len(run) >= 3 else None)
        run = []
    (drop.update(run) if len(run) >= 3 else None)
    return [match for index, match in enumerate(matches) if index not in drop]


def _typographically_supported(document, match):
    """A generic one-word heading found by wording is kept only when the line is set like a heading (bold or larger than the body text) on a page with typography; without typography
    on the page, or in a paper whose headings carry none, the wording is all there is."""
    title = re.sub(r"^[\dIVXA-Z.]+\s+", "", match.group().strip()).strip(" :").lower()
    if title not in _GENERIC_HEADINGS:
        return True
    body, offset = body_size(document.pages), 0
    for page in document.pages:
        if match.start() < offset + len(page.text) + 1:
            whole = re.sub(r"\s+", " ", match.group()).strip(" :").lower()  # the line as it stands, number included: the "Results" of a table header is not the "3 Results" heading
            lines = [line for line in (page.layout or []) if re.sub(r"\s+", " ", line["text"]).strip(" :").lower() == whole]
            # set like a heading (bold or larger) and standing alone: a table's column header is one cell of a row, a bullet's first word one line of a block of several
            return not page.layout or body is None or any((line["bold"] or line["size"] >= body * 1.1) and line.get("block_lines", 1) == 1 and not shares_row(line, page.layout) for line in lines)
        offset += len(page.text) + 1
    return True


MIN_OUTLINE, MIN_OUTLINE_FOUND = 3, 0.6  # an outline is used when it has this many entries and this share of them is found on their pages; otherwise detection falls back to wording and layout
_KEPT_WITH_OUTLINE = re.compile(r"(?i:abstract|references|bibliography|acknowledge?ments?|appendix|appendices|author contributions|limitations|ethics statement|broader impacts?)\b")  # headings outlines often leave out


_SECTION_NUMBER = re.compile(r"(?:[A-Z]|\d+)(?:\.\d+)*\.?")


class _OutlineHeading:
    """A heading line located from the PDF outline, shaped like the regex matches the parser uses (start, end, group, groupdict)."""

    def __init__(self, start, end, title):
        self._start, self._end, self.title = start, end, title

    def start(self):
        return self._start

    def end(self):
        return self._end

    def group(self, *_):
        return self.title

    def groupdict(self):
        return {"title": self.title}


def _plain(title):
    """A heading compared without its numbering, case or punctuation: "3.1 Reward Modelling Phase:" and "Reward Modelling Phase" are the same."""
    title = re.sub(r"^\s*(?:(?:[A-Z]|\d+|[IVX]+)(?:\.\d+)*\.?\s+)", "", title.strip())
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", title.lower()).split())


def _outline_matches(document, text, matches):
    """The headings of a paper whose PDF carries an outline, or None to keep the parser's own detection: each outline entry located as a line on its page (or the next), in order, each line
    once. A line the wording or layout rules took as a heading is kept only when the outline lists it, or when it is an abstract, reference, acknowledgement or appendix heading (outlines often
    omit those): a figure's axis label ("1 Revisions") that looks like a numbered heading is not a section. Used only when at least MIN_OUTLINE_FOUND of the entries are found, so an outline
    that does not describe the text (a different edition, a broken file) changes nothing."""
    outline = getattr(document, "outline", None) or []
    if len(outline) < MIN_OUTLINE:
        return None
    starts, position = {}, 0
    for page in document.pages:
        starts[page.page_number] = (position, position + len(page.text))
        position += len(page.text) + 1
    lines = [(m.start(), m.group()) for m in re.finditer(r"[^\n]+", text)]
    previous = {offset: lines[i - 1] for i, (offset, _) in enumerate(lines) if i}
    used, found, cursor = set(), [], 0
    for _level, title, page in outline:
        wanted = _plain(title)
        if not wanted or page not in starts:
            continue
        low, high = starts[page][0], starts.get(page + 1, starts[page])[1]
        known = next((m for m in matches if max(low, cursor) <= m.start() <= high and m.start() not in used and _plain(m.group()) == wanted), None)
        if known is not None:  # the wording or layout rules already read this heading, with its number ("D Additional Empirical Results"): keep their reading
            used.add(known.start())
            found.append(_OutlineHeading(known.start(), known.end(), known.groupdict().get("title") or known.group().strip()))
            cursor = known.start() + 1
            continue
        for offset, line in lines:
            if offset < max(low, cursor) or offset > high or offset in used:
                continue
            have = _plain(line)
            if have == wanted or (len(wanted) >= 12 and (have.startswith(wanted[:30]) or (len(have) >= 12 and wanted.startswith(have)))):
                head = line.strip()
                at = head.lower().find(title.lower()[:20])
                if len(have) > len(wanted) + 20 and at >= 0:  # a run-in heading ("Reward Modelling Phase: In the second phase ..."): the title, not the paragraph, is the heading
                    head = head[:at + len(title)]
                lead = len(line) - len(line.lstrip())
                start, end = offset + lead, offset + lead + len(head)
                number = previous.get(offset)
                if number and _SECTION_NUMBER.fullmatch(number[1].strip()) and number[0] not in used:  # the text layer put the heading's number on a line of its own ("5" then "Routing analysis")
                    head, start = f"{number[1].strip()} {head}", number[0] + len(number[1]) - len(number[1].lstrip())
                used.add(offset)
                found.append(_OutlineHeading(start, end, head))
                cursor = offset + 1
                break
    if len(found) < MIN_OUTLINE_FOUND * len(outline):
        return None
    kept = [m for m in matches if _KEPT_WITH_OUTLINE.match(m.group().strip()) and not any(f.start() <= m.start() < f.end() + 1 for f in found)
            and _plain(m.group()) not in {_plain(f.title) for f in found}]
    return sorted([*found, *kept], key=lambda m: m.start())


def _page_of(document, offset):
    position = 0
    for page in document.pages:
        position += len(page.text) + 1
        if offset < position:
            return page.page_number
    return document.pages[-1].page_number if document.pages else None


class ScientificSectionParser:
    """
    Detects high-level scientific paper sections
    using common research-paper headings.
    """

    def parse(self, document: RawDocument) -> Paper:

        text = join_split_numbers(document.full_text)

        matches = sorted([*SECTION_PATTERN.finditer(text), *_INLINE_ABSTRACT.finditer(text)], key=lambda m: m.start())

        back = next((m.start() for m in matches if _BACK_MATTER_HEADING.match(m.group().strip())), None)

        if back is not None:  # lettered appendix headings, only once the back matter has begun

            matches = sorted(
                [*matches, *(m for m in _LETTERED_APPENDIX.finditer(text) if m.start() > back)],
                key=lambda m: m.start(),
            )

        extra, replaced = _layout_matches(document, text, matches, back) if document.pages else ([], set())
        layout_starts = {m.start() for m in extra}
        matches = sorted([*(m for m in matches if m.start() not in replaced), *extra], key=lambda m: m.start())
        if document.pages and len(layout_headings(document.pages)) >= MIN_TYPOGRAPHIC_HEADINGS:  # typography tells headings from text only where the paper's headings have any
            matches = [m for m in matches if m.start() in layout_starts or _typographically_supported(document, m)]
        matches = _drop_name_lists(text, matches)
        outlined = _outline_matches(document, text, matches)
        if outlined is not None:
            matches = outlined
        outline_starts = {m.start() for m in matches if isinstance(m, _OutlineHeading)}

        if not matches:
            sections = [
                PaperSection(
                    title="Full Paper",
                    content=text.strip(),
                )
            ]
        else:
            sections = []

            front = text[:matches[0].start()].strip()

            if front:  # title and abstract text before the first recognised heading

                sections.append(PaperSection(title="Front Matter", content=front, page_number=_page_of(document, 0)))

            for index, match in enumerate(matches):

                start = match.end()

                end = (
                    matches[index + 1].start()
                    if index + 1 < len(matches)
                    else len(text)
                )

                sections.append(
                    PaperSection(
                        title=match.groupdict().get("title") or match.group().strip(),
                        content=text[start:end].strip(),
                        page_number=_page_of(document, match.start()),
                        heading_source="outline" if match.start() in outline_starts else "layout" if match.start() in layout_starts else "text",
                    )
                )

        for page in document.pages:
            page.layout = []  # typography is only needed to find headings; it is not kept in the paper or its saved session

        return Paper(
            source_path=document.source_path,
            metadata=document.metadata,
            pages=document.pages,
            sections=split_reference_blocks(sections),
        )


def absorbed_heading_candidates(paper: Paper) -> list:
    """Lines inside a recognised section's body that look like a heading the parser did not recognise (so the text after them
    was filed under the previous section). Report-only: sections are never changed. Front matter and bibliography are not
    inspected (author names and reference titles have the same shape)."""

    found = []

    for section in paper.sections:

        if _SKIPPED_TITLES.match(section.title):
            continue

        lines = [line.strip() for line in section.content.splitlines()]

        for before, line in zip(lines, lines[1:]):

            if line and _UNNUMBERED_TITLE.match(line) and _SENTENCE_END.search(before):
                found.append((section.title, line))

    return found
