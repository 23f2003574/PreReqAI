"""Source-grounded evidence for detected concepts: the paper's own sentences that mention them, with where they are.

A passage is {passage_id, sentence, page_number, section, concepts}: `sentence` is copied verbatim from the paper (never paraphrased or trimmed), and a
sentence is kept only if it is an exact substring of the text of the page it cites; `page_number` is None for a session saved before pages were
recorded (the passage is then kept, without a page). `passage_id` is "p-" and ten hex digits of a hash of the section and the sentence, so it is stable
across runs and the same sentence has the same id for every concept it supports. A concept gets at most MAX_PER_CONCEPT passages, instructional
sections first, then paper order, and no sentence appears twice for a concept. The bibliography and acknowledgements are never quoted."""
import hashlib
import re
from functools import lru_cache

from backend.concepts.concept_registry import ConceptRegistry
from backend.concepts.rule_based_concept_detector import _BACK_MATTER, alias_context_cue
from backend.prerequisites.missing_prerequisite_analyzer import section_role

MAX_PER_CONCEPT = 3
MIN_SENTENCE_CHARS, MAX_SENTENCE_CHARS = 30, 400
MAX_RESIDUE, MIN_LETTERS = 0.35, 25  # a candidate that is more than 35% numeric tokens or symbols, or has under 25 letters, is chart or table residue
from backend.sentences import split_sentences, is_continuation_fragment
_ROLE_RANK = {"instructional": 0, "other": 1, "related": 2}
_TRAILING_PAGE_NUMBER = re.compile(r"(?<=[.!?])\s*\n\s*\d{1,3}\s*$")  # "... in the model.\n6": the page number that follows the last sentence of a page
_DEFINITION = re.compile(r"\b(?:is|are|was|refers? to|denotes?|defined? as|is defined|called|known as|consists? of|we (?:propose|introduce|use|define|present|apply)|allows?|enables?|instead of)\b", re.I)
_CAPTION = re.compile(r"^(?:fig(?:ure)?|table|algorithm|listing)\.?\s*\d+", re.I)


_CAPTION_LABEL = re.compile(r"^(?:fig(?:ure)?|table|algorithm|listing)\.?\s*\d+[a-z]?\s*[:.|]", re.I)  # "Figure 8: ..." is a caption; "Figure 8 shows ..." is prose about it


_CODE_TOKEN = re.compile(r"\b\w+(?:\.\w+)+\(|\b\w+\s*=\s*(?=[\w\[(])|\[:,|\bimport\s+\w+|\bnp\.|\bplt\.")


def figure_text(sentence):
    """True for text that belongs to a figure or table rather than the paper's prose: a caption ("Figure 8: ...", "Table 2: ..."; it is kept as its own evidence, see parsing/captions.py)
    or a figure's internal labels ("Standard Prompting Model Output Model Input", "540B Model Output 540B Model Output"): no ordinary lower-case word and no sentence ending, or the same
    word pairs repeated over and over. Such text answers "What does Figure N show?" only; it is never quoted as what a section says."""
    text = " ".join(str(sentence).split())
    if _CAPTION_LABEL.match(text):
        return True
    if len(_CODE_TOKEN.findall(text)) >= 2:  # a notebook's code cell ("y_pred = model.predict(X_test)"), not what a section says (26 Dec 2026)
        return True
    words = re.findall(r"[A-Za-z][A-Za-z\-']*", text)
    if not words:
        return True
    ordinary = [w for w in words if w.islower() and len(w) >= 3]
    if not ordinary and not text.endswith((".", "?", "!", ".\u201d", ".\"")):
        return True
    pairs = list(zip(words, words[1:]))
    return len(pairs) >= 4 and len(set(pairs)) <= len(pairs) / 2 and len(ordinary) < len(words) / 2


def residue_share(sentence):
    """How much of a 'sentence' is chart or table residue (axis ticks, numbers, one-word lines) rather than prose: the larger of the share of numeric tokens and of
    characters that are not letters or spaces, and 1.0 for text made of many short lines."""
    tokens = sentence.split()
    if not tokens:
        return 1.0
    numeric = sum(1 for token in tokens if re.fullmatch(r"[-+\u2212]?[\d.,%/()]+|[\d.]+[a-zA-Z]?", token)) / len(tokens)
    visible = [c for c in sentence if not c.isspace()]
    symbols = sum(1 for c in visible if not c.isalpha()) / max(1, len(visible))
    lines = [line for line in sentence.split("\n") if line.strip()]
    short = len(lines) >= 5 and sum(len(line.split()) <= 2 for line in lines) / len(lines) > 0.6
    return 1.0 if short else max(numeric, symbols * 0.8)


def usefulness(sentence, section, concept_terms):
    """A score for ranking the sentences that mention a concept: a definitional or methodological verb, the concept early in the sentence and not just once in a list, a
    sentence of prose length, in an instructional section; captions and sentences full of symbols score lower."""
    words = sentence.split()
    score = 2.0 if _DEFINITION.search(sentence) else 0.0
    first = concept_terms.search(sentence)
    if first:
        score += 1.0 if first.start() < max(40, len(sentence) // 3) else 0.0
        score += min(2, len(concept_terms.findall(sentence)) - 1) * 0.5
    score += 1.0 if 8 <= len(words) <= 45 else -1.0
    score += {0: 1.5, 1: 0.5, 2: -0.5}[_ROLE_RANK[section_role(section)]]
    bare = re.sub(r"^(?:\d+(?:\.\d+)*\.?|[IVX]+\.)\s*", "", section.strip()).lower()
    score += 1.0 if bare.startswith(("abstract", "introduction", "preliminar", "background", "method", "approach", "model")) else 0.0
    score -= 1.5 if re.match(r"^(?:appendix\b|[A-Z](?:\.\d+)*\s+\S)", section.strip()) else 0.0  # an appendix: implementation detail rather than where the concept is introduced
    score -= 1.5 if _CAPTION.match(sentence) else 0.0
    score -= 3.0 * residue_share(sentence)
    score -= 0.3 * max(0, sentence.count("\n") - 3)
    return score


@lru_cache(maxsize=None)
def _pattern(concept):
    """One compiled alternation of a concept's name and aliases: whole words, a plural, a hyphen or a space between words."""
    terms = sorted({concept.name, *concept.aliases}, key=len, reverse=True)
    body = "|".join(r"[\s\-]+".join(re.escape(word) for word in re.split(r"[\s\-]+", term)) + r"s?" for term in terms)
    return re.compile(rf"(?<![A-Za-z0-9])(?:{body})(?![A-Za-z0-9])", re.IGNORECASE)


def passage_id(section, sentence):
    return "p-" + hashlib.sha1(f"{section}\n{sentence}".encode("utf-8")).hexdigest()[:10]


def _page_of(pages, number, sentence):
    """The page that really holds `sentence` (the paragraph's page or the next one, for a paragraph that crosses a page break), else None."""
    for candidate in (number, number + 1):
        if sentence in pages.get(candidate, ""):
            return candidate
    return None


_QUOTABLE_CACHE: dict = {}  # id(paper) -> (signature of its text, candidates); an entry goes when its paper is collected


def _signature(paper):
    paragraphs = tuple((p.content, p.section_title, getattr(p, "page_number", None)) for p in getattr(paper, "paragraphs", []) or [])
    pages = tuple((page.page_number, len(page.text), hash(page.text)) for page in getattr(paper, "pages", []) or [])
    return hash((paragraphs, pages))


def quotable_sentences(paper):
    """A fresh list (callers sort it) of the paper's quotable sentences; the work is done once per unchanged paper, and again as soon as its paragraphs or pages change. See `_quotable_sentences`."""
    import weakref

    key, signature = id(paper), _signature(paper)
    held = _QUOTABLE_CACHE.get(key)
    if held is None or held[0] != signature:
        if held is None:
            try:
                weakref.finalize(paper, _QUOTABLE_CACHE.pop, key, None)
            except TypeError:
                return _quotable_sentences(paper)  # an object that cannot be weakly referenced is never cached
        held = _QUOTABLE_CACHE[key] = (signature, _quotable_sentences(paper))
    return list(held[1])


def _quotable_sentences(paper):
    """[(role rank, paragraph order, sentence order, section, sentence, page)] for every sentence of the paper that may be quoted (body sections only, residue removed, each one an exact
    part of the text of the page it cites), in paper order."""
    pages = {page.page_number: page.text for page in getattr(paper, "pages", []) or []}
    candidates = []  # (role rank, paragraph order, sentence order, section, sentence, page)
    for order, paragraph in enumerate(getattr(paper, "paragraphs", []) or []):
        section = (paragraph.section_title or "").strip()
        if _BACK_MATTER.match(section):
            continue
        for position, sentence in enumerate(split_sentences((paragraph.content or "").strip())):
            sentence = _TRAILING_PAGE_NUMBER.sub("", sentence).strip()  # a prefix of the page text, so still an exact quotation
            if not MIN_SENTENCE_CHARS <= len(sentence) <= MAX_SENTENCE_CHARS or residue_share(sentence) > MAX_RESIDUE or sum(c.isalpha() for c in sentence) < MIN_LETTERS:
                continue
            if is_continuation_fragment(sentence):  # it starts mid-sentence (or mid-word): not a complete sentence, so never quoted as one
                continue
            number = getattr(paragraph, "page_number", None)
            if number is not None and pages:
                number = _page_of(pages, number, sentence)
                if number is None:
                    continue  # it is not in the page it would cite: never quote it as if it were
            candidates.append((_ROLE_RANK[section_role(section)], order, position, section, sentence, number))
    candidates.sort(key=lambda item: item[:3])
    return candidates


def _page_lines(paper, number):
    return {line.strip() for page in getattr(paper, "pages", []) or [] if page.page_number == number for line in page.text.split("\n")}


def _flat(text):
    return re.sub(r"\s+", " ", text or "").strip()


_ROW_WORDS = {"len": "length", "dim": "dimension", "dims": "dimension", "n": "number", "num": "number", "lr": "learning rate", "bs": "batch size", "ctx": "context", "attn": "attention",
              "emb": "embedding", "vocab": "vocabulary", "kv": "key value", "max": "maximum", "min": "minimum"}
KEY_VALUE_HEADERS = {"parameter", "parameters", "hyperparameter", "hyperparameters", "setting", "settings", "name", "key", "option", "property", "item", "configuration", "config"}


def label_terms(label):
    """The words of a key-value row's label with abbreviations spelled out ("context_len" -> context, length), without the raw label."""
    return " ".join(_ROW_WORDS.get(word, word) for word in re.split(r"[_\-./ ]+", str(label).lower()) if word)


def row_words(label):
    """The label of a key-value table row with its abbreviations spelled out: "context_len" reads "context_len context length", so a question that says "context length" finds it."""
    return f"{label} " + " ".join(_ROW_WORDS.get(word, word) for word in re.split(r"[_\-./ ]+", str(label).lower()) if word)


_SIZE = r"~?\d+(?:\.\d+)?\s*[BMKT]"
_SIZE_ONLY = re.compile(rf"^{_SIZE}$", re.IGNORECASE)
_SIZED_LABEL = re.compile(rf"^(?P<family>[A-Za-z][\w.\-]*(?:\s+[A-Za-z][\w.\-]*)*?)\s+(?:{_SIZE}|-)$", re.IGNORECASE)


_NUMBER_CELL = re.compile(r"^[-+]?\d+(?:\.\d+)?%?$")


def _subheaders(header, second):
    """{header: [sub-column names]} when the row under the header row names the same k >= 2 sub-columns under every column and holds no number ("standard CoT standard CoT ...",
    chain-of-thought Table 2), else {}: the layout reader puts a two-level header's lower line in one row."""
    names = [h for h in header[1:] if h]
    words = " ".join(cell for cell in second[1:] if cell).split()
    if not names or not words or any(re.search(r"\d", w) for w in words) or len(words) % len(names) or len(words) // len(names) < 2:
        return {}
    k = len(words) // len(names)
    groups = [words[i * k:(i + 1) * k] for i in range(len(names))]
    return dict(zip(names, groups)) if all(group == groups[0] for group in groups) else {}


_VALUE_CELL = re.compile(r"^[-+]?\d+(?:\.\d+)?%?(?:\s+[-+]?\d+(?:\.\d+)?%?)*$")


def _spanning_header(rows):
    """(headers, index of the first data row) for a table whose header takes several rows and whose lowest named header row repeats the same sub-column names under each group
    ("French | German" over "Arc-c HellaS MMLU" twice, "SingleOp | SingleEq" over "standard CoT ...") (28 Dec 2026): each column is named by its group and its sub-column ("French
    Arc-c", "SingleOp (CoT)"). A group label printed over any column of its block names the whole block. None when the table has no such header."""
    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]
    start = next((i for i, row in enumerate(rows) if [c for c in row[1:] if c] and sum(bool(_VALUE_CELL.match(c)) for c in row[1:] if c) * 2 >= len([c for c in row[1:] if c])), None)
    if not start or start < 2 or width < 4:
        return None
    block = [list(row) for row in rows[:start]]
    for row in block[1:]:  # "standard CoT standard CoT ..." printed in one cell over one value column each
        words = " ".join(c for c in row[1:] if c).split()
        if len(words) == width - 1 and sum(bool(c) for c in row[1:]) < width - 1 and not any(re.search(r"\d", w) for w in words):
            row[1:] = words
    for depth in range(len(block) - 1, 0, -1):
        sub = block[depth]
        if sum(bool(row[0]) for row in block[:depth + 1]) > 1:  # rows that each have a label are settings held as words ("Optimizer | sgd ...", "Activation | SELU ..."), not lines of a header
            continue
        for period, first in ((p, f) for f in range(1, width - 3) for p in range(2, 7)):
            span = sub[first:first + period]
            count = (width - first) // period
            if count < 2 or not all(span) or len(set(span)) < period or any(sub[first + k * period:first + (k + 1) * period] != span for k in range(count)) or any(sub[first + count * period:]):
                continue
            groups = block[depth - 1]
            headers = [" ".join(row[i] for row in block if row[i]) for i in range(width)]
            for k in range(count):
                columns = range(first + k * period, first + (k + 1) * period)
                name = " ".join(groups[i] for i in columns if groups[i])
                if not name:
                    return None
                for i in columns:
                    headers[i] = f"{name} ({sub[i]})" if sub[i].lower() in ("standard", "cot") else f"{name} {sub[i]}"
            return headers, start
    return None


_CONDITION_SUFFIX = re.compile(r"\s+(?P<condition>standard(?:\s+prompting)?|chain[\s-]+of[\s-]+thought(?:\s+prompting)?)$", re.IGNORECASE)
_CONDITION_START = re.compile(r"^(?P<condition>standard(?:\s+prompting)?|chain[\s-]+of[\s-]+thought(?:\s+prompting)?|\+\s*ext\.?\s*calc\.?)(?:\s+|$)", re.IGNORECASE)
_DELTA = re.compile(r"\s*\((?:[+\-−]\s*\d+(?:\.\d+)?)\)")


def _condition_row(row, model, width):
    """(label, values) of a sub-row that gives one prompting condition of the model above it (28 Dec 2026, chain-of-thought Table 1): "UL2 20B Standard" is UL2 20B under standard
    prompting; a row whose label cell is empty and whose first value starts "Chain of thought 4.4 (+0.3)" is that model with chain of thought, its numbers spread over the
    columns in order once the "(+0.3)" gains over the row above are dropped; "+ ext. calc" is the model with an external calculator. None for any other row."""
    label = row[0] if row else ""
    suffix = _CONDITION_SUFFIX.search(label)
    if suffix and model and re.fullmatch(r"\([^()]*\)", label[:suffix.start()].strip()):  # "(text-davinci-002) Chain of thought": the second line of the model above's label (25 Dec 2026)
        return f"{model} ({' '.join(suffix.group('condition').lower().split())})", None
    if suffix and label[:suffix.start()].strip():
        return f"{label[:suffix.start()].strip()} ({suffix.group('condition').lower()})", None
    cells = list(row[1:])
    start = _CONDITION_START.match(label) if label else (_CONDITION_START.match(cells[0]) if cells and cells[0] else None)
    if not start or not model:
        return None
    if not label:
        cells[0] = cells[0][start.end():]
    numbers = _DELTA.sub("", " ".join(c for c in cells if c)).split()
    values = numbers if len(numbers) == width - 1 and all(_NUMBER_CELL.match(n) for n in numbers) else None
    return f"{model} ({' '.join(start.group('condition').lower().split())})", values


def _as_printed(cell, text):
    """The cell with the spaces its page has: a table reader can drop narrow ones ("LearningRate" for "Learning Rate"), and `verify_table_row` then rejects the row. Only a cell with a letter that is not already on the page is looked up."""
    if not text or not 3 <= len(cell) <= 80 or cell in text or not re.search(r"[A-Za-z]", cell):
        return cell
    glyph = re.compile(r"\(cid:\d+\)")  # a glyph the table reader could not decode stands for any one non-ASCII character of the page
    pieces = [r"[^\x00-\x7f]" if glyph.fullmatch(part) else r"\s?".join(re.escape(c) for c in part) for part in re.split(r"(\(cid:\d+\))", "".join(cell.split())) if part]
    match = re.search(r"(?<!\w)" + r"\s?".join(pieces) + r"(?!\w)", text)
    return match.group(0) if match else cell


def table_row_passages(paper, words=False):
    """One evidence passage per data row of every table whose rows were extracted: [{passage_id, sentence, page_number, section, concepts, kind="table_row", table, row_label, cells}]. `sentence` is
    "Table N (caption) row <label>: <column>: <value>; ..." built only from the extracted cells and the caption, so it is a stored text a citation can be checked against, and `cells` lists every cell value used.
    `headers` are the table's column headers. A row with no number in it, a table without a label or a header row, and tables whose rows were not found (nothing is invented for them) give no passage. `verify_table_row` checks the cells against the page.
    `words=True` gives only the rows without a number instead ("Optimizer | sgd | adam")."""
    passages = []
    printed = {page.page_number: _flat(page.text) for page in getattr(paper, "pages", []) or []}
    for table in getattr(paper, "tables", []) or []:
        rows = [[_as_printed(_flat(c), printed.get(table.page_number)) for c in row] for row in (table.rows or [])]
        if not getattr(table, "detected", True) or len(rows) < 2 or not table.label:
            continue
        if any(p.get("layout") == "labelled_records" for p in getattr(table, "row_provenance", None) or [] if isinstance(p, dict)):
            continue  # an example box ([label, passage] rows, backend/parsing/record_tables.py) has no header row and no figures to cite: its passages are prose the sentence search already quotes
        header, first = rows[0], 1
        spanning = _spanning_header(rows)
        if spanning:  # a group header over repeated sub-columns ("French" over "Arc-c HellaS MMLU"): each column named by both, not "column N" (28 Dec 2026)
            header, first = spanning
        caption = _flat(table.caption)[:140]
        family = ""
        subheaders = _subheaders(header, rows[first - 1] if spanning else rows[1])  # "standard CoT" under each benchmark: the two values of a cell are those two conditions (27 Dec 2026)
        conditions = any(_CONDITION_SUFFIX.search(row[0]) for row in rows[first:] if row and row[0])
        if conditions and header[0] == "" and len(header) > 1 and header[1].lower().startswith("prompting "):
            header = ["", header[1][len("prompting "):], *header[2:]]  # the label column's own header ("Prompting") printed into the first benchmark's
        model = ""
        for row in rows[first:]:
            label = row[0] if row else ""
            condition = _condition_row(row, model, len(header)) if conditions else None
            text_values = None
            if condition:  # "UL2 20B Standard", then "Chain of thought ...", then "+ ext. calc": one model under each prompting condition (28 Dec 2026)
                label = condition[0]
                if _CONDITION_SUFFIX.search(row[0]):
                    model = label.rsplit(" (", 1)[0]
                if condition[1]:
                    text_values = [(header[i] if i < len(header) and header[i] else f"column {i}", v) for i, v in enumerate(condition[1], start=1)]
            sized = _SIZED_LABEL.match(label)
            if sized and sized.group("family").strip(" -"):
                family = sized.group("family").strip(" -")  # "PaLM 8B": the rows below that give only a size ("62B", "540B") are PaLM's
            elif _SIZE_ONLY.match(label) and family:
                label = f"{family} {label}"  # a continuation row of a grouped table names its model by size alone (27 Dec 2026)
            elif label and not _SIZE_ONLY.match(label):
                family = ""
            raw = row[0] if row else ""
            values = text_values or [(header[i] if i < len(header) and header[i] else f"column {i}", _DELTA.sub("", v) if conditions else v) for i, v in enumerate(row) if i and v]
            if not label or not values or any(re.search(r"\d", v) for _, v in values) == words:
                continue
            split = {h: list(zip(subheaders.get(h, []), v.split())) for h, v in values if len(v.split()) > 1 and len(v.split()) == len(subheaders.get(h, [])) and all(_NUMBER_CELL.match(x) for x in v.split())}
            text = f"Table {table.label} ({caption}) row {label}: " + "; ".join(f"{h} ({' / '.join(subheaders[h])}): {v}" if h in split else f"{h}: {v}" for h, v in values)
            pair = f"{label} {row[1]}" if len(row) == 2 and len(header) == 2 and header[0].lower() in KEY_VALUE_HEADERS and row[1] else ""
            if pair and pair in _page_lines(paper, table.page_number):  # a parameter/value table the layout reader joined row by row (pdf_ingestion_engine._join_table_rows): the row is quoted as the page line it is
                passages.append({"passage_id": passage_id(f"Table {table.label}", pair), "sentence": pair, "page_number": table.page_number, "section": f"Table {table.label}: {caption.split(':', 1)[-1].strip(' .')}"[:90],
                                 "concepts": [], "kind": "table_row", "table": table.label, "row_label": label, "headers": [h for h in header if h], "cells": [label, row[1]]})
                continue
            passages.append({"passage_id": passage_id(f"Table {table.label}", text), "sentence": text, "page_number": table.page_number, "section": f"Table {table.label}", "concepts": [], "kind": "table_row",
                             "table": table.label, "row_label": label, "headers": [h for h in header if h], "cells": [raw, *([c for c in row[1:] if c] if conditions else [v for _, v in values])],
                             "values": {h: [(condition, value) for condition, value in pairs] for h, pairs in split.items()}})  # the cells as printed, so the page check still finds them
    return passages


def verify_table_row(paper, passage):
    """Whether every cell of a table-row passage is a verbatim part of the text of the page it cites (whitespace ignored) and the passage cites a real table of the paper."""
    pages = {page.page_number: _flat(page.text) for page in getattr(paper, "pages", []) or []}
    text = pages.get(passage.get("page_number"))
    known = {t.label for t in getattr(paper, "tables", []) or []}

    def tidy(value):  # a minus is written as U+2212 or a hyphen, and an interval as "(0.814,0.821)" or "(0.814, 0.821)": the same figures
        return re.sub(r"\s*([,()\[\]])\s*", r"\1", value.replace("\u2212", "-"))

    text = tidy(text) if text else text
    return text is not None and passage.get("table") in known and all(tidy(_flat(cell)) in text for cell in passage.get("cells", []))


def build_evidence(paper, limit=MAX_PER_CONCEPT):
    """{concept name: [passage, ...]} for the paper's detected concepts that have at least one quotable sentence, strongest first."""
    concepts = list(getattr(paper, "concepts", []) or [])
    registry = {c.name: c for c in ConceptRegistry(custom=True).all()}
    candidates = quotable_sentences(paper)
    candidates.sort(key=lambda item: item[:3])  # paper order; the ranking per concept below decides which of them are shown
    result = {}
    for concept in concepts:
        entry = registry.get(concept.name)
        if entry is None:
            continue
        pattern, seen, ranked = _pattern(entry), set(), []
        for order, (_, _, _, section, sentence, number) in enumerate(candidates):
            key = " ".join(sentence.split()).casefold()
            if key in seen or not pattern.search(sentence):
                continue
            seen.add(key)
            ranked.append((-usefulness(sentence, section, pattern), order, section, sentence, number))
        ranked.sort(key=lambda item: item[:2])  # most useful first; equal scores keep paper order, so the result is deterministic
        passages = []
        for _, _, section, sentence, number in ranked[:limit]:
            mentioned = [c.name for c in concepts if c.name in registry and _pattern(registry[c.name]).search(sentence)]
            found = pattern.search(sentence)
            cue = alias_context_cue(entry, sentence.lower(), found.start(), found.end(), (found.group().lower().rstrip("s"), found.group().lower())) if entry.alias_context else None
            passages.append({"passage_id": passage_id(section, sentence), "sentence": sentence, "page_number": number, "section": section, "concepts": mentioned,
                             "matched_term": found.group(), "context": cue or ""})
        if passages:
            result[concept.name] = passages
    return result
