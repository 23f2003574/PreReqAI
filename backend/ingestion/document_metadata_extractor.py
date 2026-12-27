import re
import pymupdf as fitz  # PyMuPDF; "import fitz" prints a deprecation notice to stdout

from dataclasses import dataclass

from .text_cleaning import clean_pdf_text


# Titles that word processors and converters write when the author set none: "Microsoft Word - paper.docx", "untitled", "paper.docx".
_PLACEHOLDER_TITLE = re.compile(
    r"^(?:untitled(?:[ _-]?\d+)?|microsoft (?:word|powerpoint|excel) - .*|.*\S\.(?:docx?|tex|odt|rtf|pdf|pptx?|txt|dvi))$", re.IGNORECASE
)


# Authors that word processors and converters fill in when the person set none: the account name of whoever saved the file.
_PLACEHOLDER_AUTHOR = re.compile(r"^(?:unknown|anonymous|admin|administrator|user|owner|author|default|root|guest|unspecified)$", re.IGNORECASE)


def _join_spans(spans) -> str:
    """The text of a line's spans: a space between them, except where the next span starts right after the previous one ends. Small capitals are set as a large
    first letter and smaller letters of the same word, which are separate spans: "S EMI -S UPERVISED" must read "SEMI-SUPERVISED" (26 Dec 2026)."""
    text, previous = "", None
    for span in spans:
        raw = span["text"]
        if not raw.strip():
            if text and not text.endswith(" "):
                text += " "  # a span of only a space is the word break between two spans
            continue
        box = span.get("bbox")
        touching = previous is not None and box and previous.get("bbox") and box[0] - previous["bbox"][2] < 0.2 * max(span.get("size", 10), 1)
        text += raw if touching or not text or text.endswith(" ") else " " + raw
        previous = span
    return " ".join(text.split())


@dataclass
class DocumentMetadata:
    title: str
    author: str
    subject: str
    keywords: str
    creator: str
    producer: str
    page_count: int


MOST_NAMES = 0.6  # a line of comma-separated items is an author line when at least this share of them are person names


class DocumentMetadataExtractor:
    """
    Extracts metadata embedded inside a PDF document.
    """

    def extract(self, file_path: str) -> DocumentMetadata:

        with fitz.open(file_path) as pdf:

            return self.extract_from(pdf)

    def extract_from(self, pdf) -> DocumentMetadata:
        """The metadata of an already-open PDF, so a caller that has the
        document open does not parse the file a second time."""

        metadata = {key: clean_pdf_text(value) if isinstance(value, str) else value for key, value in (pdf.metadata or {}).items()}

        embedded_title = (metadata.get("title", "") or "").strip()
        if _PLACEHOLDER_TITLE.match(embedded_title):  # not a real title: fall back to the first page
            embedded_title = ""

        embedded_author = (metadata.get("author", "") or "").strip()
        if _PLACEHOLDER_AUTHOR.match(embedded_author):  # not a person: fall back to the first page
            embedded_author = ""

        return DocumentMetadata(
            title=embedded_title or self._title_from_first_page(pdf) or "Unknown Title",
            author=embedded_author or self._author_from_first_page(pdf) or "Unknown Author",
            subject=metadata.get("subject", ""),
            keywords=metadata.get("keywords", ""),
            creator=metadata.get("creator", ""),
            producer=metadata.get("producer", ""),
            page_count=len(pdf),
        )

    @staticmethod
    def _title_from_first_page(pdf) -> str:
        """Most PDFs carry no title metadata: use the largest line among the first few lines of page one
        (the first of them when sizes tie), or "" when the page has no text."""
        if not len(pdf):
            return ""
        lines = []
        for block in pdf[0].get_text("dict").get("blocks", []):
            for line in block.get("lines", []):
                text = clean_pdf_text(_join_spans(line["spans"]))
                if text:
                    lines.append((max(span["size"] for span in line["spans"]), text))
        head = lines[:5]
        if not head:
            return ""
        size, text = max(head, key=lambda item: item[0])
        if size - min(item[0] for item in head) < 1:  # one font size throughout: nothing marks a title, keep the first line
            return text[:200]
        # A long title wraps onto several lines of the same (largest) size: join the run that follows the first of them.
        start = next(index for index, item in enumerate(head) if item[0] == size)
        run = []
        for line_size, line_text in head[start:]:
            if abs(line_size - size) >= 0.5:
                break
            run.append(line_text)
        return " ".join(run)[:200]

    _WORD = re.compile(r"^[\w.'\-]+$")
    # Lowercase particles inside a surname ("Jan van der Berg"); a name never starts or ends with one.
    _PARTICLES = frozenset({"van", "von", "der", "den", "de", "del", "della", "di", "da", "dos", "das", "du", "la", "las", "le", "les", "los", "lo", "bin", "ibn", "al", "el", "ter", "ten", "y", "zu", "op"})
    # A multi-word particle is a run of these ("Diego de las Casas", "Jan van der Berg"): each word of it is a particle, so a run needs no separate list.

    @classmethod
    def _is_name(cls, text) -> bool:
        """2-4 words, each capitalised (accented capitals such as "Ł" or "É" included) or a lowercase particle in the middle."""
        words = text.split(" ")
        if not 2 <= len(words) <= (6 if any(w in cls._PARTICLES for w in words) else 4):
            return False
        return all(
            cls._WORD.match(word) and (word[0].isupper() or (0 < index < len(words) - 1 and word in cls._PARTICLES))
            for index, word in enumerate(words)
        )

    _NOT_AUTHORS = re.compile(r"universit|college|centre|center|faculty|institute|laborator|research|google|microsoft|department|school|abstract|@|\d|arxiv", re.I)

    _AFFILIATION = re.compile(r"universit|college|centre|center|faculty|institute|laborator|research|google|microsoft|department|school|@|\d", re.I)
    _BLOCK_END = re.compile(r"abstract|arxiv", re.I)

    @classmethod
    def _author_from_first_page(cls, pdf) -> str:
        """The author lines of page one when the metadata has none: the run of consecutive lines within the few after
        the title that are lists of person names (one author per line or several per line; affiliation and e-mail lines between authors are skipped, the abstract ends the run), or ""."""
        if not len(pdf):
            return ""
        lines = [line.strip() for line in clean_pdf_text(pdf[0].get_text()).splitlines() if line.strip()]
        title = " ".join(cls._title_from_first_page(pdf).split())
        authors: list = []
        for line in lines[1:12]:
            cleaned = re.sub(r"[*†‡§¶∗]", "", line).strip()
            if not authors and title and " ".join(line.split()) in title:
                continue  # the second line of a wrapped title ("Multi-Head Checkpoints") is title-cased like a name, but it is the title
            names = [n.strip() for n in re.split(r",|\band\b|;", cleaned) if n.strip()]
            good = [n for n in names if cls._is_name(n)]
            if names and not cls._NOT_AUTHORS.search(cleaned) and len(good) >= MOST_NAMES * len(names) and (len(names) > 1 or good):  # most items are names: one odd name does not end the list
                authors.extend(name for name in good if name not in authors)
            elif authors and not (cls._AFFILIATION.search(cleaned) and not cls._BLOCK_END.search(cleaned)):
                break  # the author block ended (abstract or other text); an affiliation line between authors does not end it
        return ", ".join(authors)
