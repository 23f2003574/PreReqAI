"""Fill-in-the-blank comprehension questions about THIS paper, made from its own verified sentences.

Each question is one of the paper's evidence passages (backend/evidence.py: a sentence that is an exact quotation of the page it cites) with the concept's term blanked out. The answer is
that term, and revealing it shows the whole sentence with its page and section, so the learner can check it in the paper. Nothing is generated: a question exists only where a quotable
sentence names a detected concept exactly once. The questions are kept apart from the global concept questions (their ids start with "paper~", never "Softmax:1"), but their outcomes
count toward the session's mastery and, with a learner profile, enter spaced review like any other answer."""
from typing import Any
import re

MIN_CHARS, MAX_CHARS = 60, 280  # a sentence shorter or longer than this is a fragment or a paragraph, not a question
MIN_OTHER_WORDS = 8  # words that remain once the term is blanked
MAX_QUESTIONS = 12
PREFIX = "paper~"
BLANK = "_____"
_HYPHEN_RESIDUE = re.compile(r"[A-Za-z]- [a-z]")  # "mod- els": a word split at a line end, which the quotation keeps exactly but a question should not show

from backend.tutor import provenance  # noqa: E402


def question_id(passage_id):
    return f"{PREFIX}{passage_id}:1"


_STOP = {"of", "the", "a", "an", "and", "for", "to", "in", "on", "with", "by"}


def _plain(text):
    return " ".join(re.sub(r"[\-\u2010-\u2015/]+", " ", str(text)).split()).lower()


def answer_forms(answer, concept=None, aliases=()):
    """Every visible form that names the answer: the answer, the concept, its registry aliases, and the initials of each multi-word name ("Grouped-Query Attention" -> GQA, "chain of
    thought" -> CoT/CT). A cloze prompt that still shows one of them answers itself."""
    names = {str(n) for n in (answer, concept, *aliases) if n and len(str(n).strip()) >= 2}
    forms = set(names)
    for name in names:
        words = re.findall(r"[A-Za-z0-9]+", name)
        if len(words) >= 2:
            forms.add("".join(w[0] for w in words).upper())
            content = [w for w in words if w.lower() not in _STOP]
            if len(content) >= 2:
                forms.add("".join(w[0] for w in content).upper())
    return forms


def shows_answer(text, forms):
    """True when `text` contains any of `forms` as a whole word: case, hyphens and spacing do not matter, except that a two-letter initialism must match in capitals ("AT" is not "at")."""
    plain = _plain(text)
    for form in forms:
        if len(form) == 2 and form.isupper():
            if re.search(rf"(?<![A-Za-z0-9]){re.escape(form)}s?(?![A-Za-z0-9])", str(text)):
                return True
        elif len(form) >= 2 and re.search(rf"(?<![a-z0-9]){re.escape(_plain(form))}s?(?![a-z0-9])", plain):
            return True
    return False


_GLOSS = re.compile(re.escape(BLANK) + r"\s*\(\s*[^()]{1,30}\)|\(\s*" + re.escape(BLANK) + r"\s*\)")  # "_____ (DPO)", "Direct Preference Optimization (_____)": the bracket glosses the blank


def _cloze(passage, concept=None, aliases=()):
    """(prompt, answer) for a passage, or None when its sentence makes a poor question. With the concept (and its aliases) given, a sentence whose prompt would still show the answer, the
    concept's name, an alias or an initialism of one, or a bracketed gloss of the blank, is rejected: the question would answer itself."""
    sentence, term = " ".join(passage["sentence"].split()), passage.get("matched_term") or ""
    if not MIN_CHARS <= len(sentence) <= MAX_CHARS or len(term) < 3 or sentence.lower().startswith(("figure", "table", "algorithm")):
        return None
    pattern = re.compile(rf"(?<![A-Za-z0-9]){re.escape(' '.join(term.split()))}(?![A-Za-z0-9])", re.IGNORECASE)
    if not 1 <= len(pattern.findall(sentence)) <= 3 or _HYPHEN_RESIDUE.search(sentence):  # every copy of the term is blanked, or the answer would stay in the question
        return None
    compound = re.compile(rf"(?<![A-Za-z0-9])(?:[A-Za-z0-9]+-)*{re.escape(' '.join(term.split()))}(?:-[A-Za-z0-9]+)*(?![A-Za-z0-9])", re.IGNORECASE)
    tokens = {m.group(0).lower() for m in compound.finditer(sentence)}
    if len(tokens) != 1:  # the term sits in two different hyphenated tokens ("GPT-3", "GPT-4"): no single answer
        return None
    term = next(m.group(0) for m in compound.finditer(sentence))  # the whole token ("GPT-3"), so no fragment such as "_____-3" is ever left in the prompt (21 Dec 2026)
    pattern = re.compile(rf"(?<![A-Za-z0-9]){re.escape(term)}(?![A-Za-z0-9])", re.IGNORECASE)
    prompt = pattern.sub(BLANK, sentence)
    if len(prompt.replace(BLANK, "").split()) < MIN_OTHER_WORDS or sum(c.isdigit() for c in sentence) > 0.15 * len(sentence):
        return None
    if concept is not None and (_GLOSS.search(prompt) or shows_answer(prompt, answer_forms(term, concept, aliases))):
        return None
    return prompt, " ".join(term.split())


SPARSE = 6  # fewer paper questions than this and the quiz says it covers only part of the paper


def coverage_note(count):
    """What the learner must know when the paper yielded few usable questions: the quiz is a partial sample, not a test of the whole paper (21 Dec 2026). Empty when there are enough."""
    if not 0 < count < SPARSE:
        return ""
    return f" Only {count} question{'s' if count != 1 else ''} could be made from this paper's text, so this quiz covers only part of it."


def build(session):
    """[{question_id, concept, prompt, answer, quotation, page_number, section, passage_id}] for the session's paper: first one question per detected concept (its best-ranked usable
    passage), in the order of the report's concept evidence (most mentioned first); then, while there is room, a second one for the concepts that have another usable passage. At most
    MAX_QUESTIONS; [] when the paper has none."""
    evidence = (getattr(session, "report", None) or {}).get("concept_evidence") or []
    usable, seen = [], set()
    for item in evidence:
        questions, aliases = [], tuple(_aliases(item["concept"]))
        for passage in item.get("passages", []):
            made = _cloze(passage, item["concept"], aliases)
            if made is not None and passage["passage_id"] not in seen and not metadata_sentence(session, passage):  # a sentence that names two concepts is one question, not two
                seen.add(passage["passage_id"])
                questions.append({"question_id": question_id(passage["passage_id"]), "concept": item["concept"], "prompt": made[0], "answer": made[1], "quotation": passage["sentence"],
                                  "page_number": passage.get("page_number"), "section": passage.get("section"), "passage_id": passage["passage_id"],
                                  "aliases": list(aliases), "kind": "cloze"})
        usable.append(questions)
    ordered = [questions[0] for questions in usable if questions] + [questions[1] for questions in usable if len(questions) > 1]
    return ordered[:MAX_QUESTIONS]


def public(question, number, total):
    """The question as served: without its answer, its quotation or its concept. The concept is the answer of a fill-in-the-blank item (and of an equation item), and beside a true/false
    claim it tells whether the sentence names it, so it is only given with the verdict. A section heading that names the answer is withheld too."""
    forms = answer_forms(question["answer"], question["concept"], question.get("aliases", ())) if question.get("kind", "cloze") == "cloze" else set()
    section = None if question["section"] and shows_answer(question["section"], forms) else question["section"]
    return {"question_id": question["question_id"], "prompt": question["prompt"], "number": number, "of": total,
            "page_number": question["page_number"], "section": section, "kind": "paper" if question.get("kind", "cloze") == "cloze" else question["kind"], "provenance": provenance.paper()}


def _aliases(concept):
    from backend.concepts.concept_registry import ConceptRegistry

    return next((c.aliases for c in ConceptRegistry(custom=True).all() if c.name == concept), ())


MATH_SUBJECTS = ("Linear Algebra", "Calculus", "Probability", "Statistics", "Information Theory", "Optimization")
MAX_CLAIMS, MAX_EQUATIONS, MAX_ORDER = 4, 3, 2
from backend import spaced_review
from backend.sentences import split_sentences


def _rank(*parts):
    import hashlib

    return hashlib.sha256("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()


def _on_page(session, sentence, page_number):
    """Whether `sentence` is a verbatim part of the text of the page it cites (whitespace aside): every comprehension question quotes the paper, never paraphrases it."""
    for page in session.paper.pages:
        if page.page_number == page_number:
            return " ".join(sentence.split()) in " ".join(page.text.split())
    return False


_CITATION = re.compile(r"\[\d+(?:\s*[,\u2013-]\s*\d+)*\]|\([A-Z][A-Za-z-]+(?: et al\.?)?,? (?:19|20)\d\d[a-z]?\)|\bet al\.")  # "[39]", "(Rafailov et al., 2023)": a claim that points at a reference is not self-contained
_CONTEXT = re.compile(r"^(?:However|Thus|Therefore|Hence|Moreover|Furthermore|Additionally|Consequently|Meanwhile|Similarly|Instead|Also|Then|Finally|But|And|So|In addition|In contrast|On the other hand|For example)\b|"
                      r"\b(?:this|these|those)\s+(?!paper\b|work\b|section\b)|\b(?:above|below|aforementioned|latter|former|respectively)\b", re.IGNORECASE)  # words that mean something only next to the sentences around them


def stands_alone(sentence):
    """True when a sentence can be shown without its paragraph: no citation marker, no connective or pointer ("However", "this", "above") to text that is not shown, brackets that close, and a normal start."""
    text = " ".join(sentence.split())
    balanced = all(text.count(a) == text.count(b) for a, b in ("()", "[]", "{}"))
    return bool(text) and text[0].isupper() and balanced and not _CITATION.search(text) and not _CONTEXT.search(text)


def _linked(concept, other):
    """True when `other` is a prerequisite of `concept`, needs it, or is one step away from it either way in the curated prerequisite rules: a statement about the one is then often true of the other."""
    from backend.prerequisites.prerequisite_detector import PrerequisiteDetector

    rules = PrerequisiteDetector.PREREQUISITE_RULES

    def reach(start):
        seen, queue = set(), [start]
        while queue:
            for nxt in rules.get(queue.pop(), ()):
                if nxt not in seen:
                    seen.add(nxt)
                    queue.append(nxt)
        return seen
    return other in reach(concept) or concept in reach(other)


def _overlaps(name, sentence):
    """True when a content word of the replacement already occurs in the sentence ("Large Language Model" in a sentence about a "language model"): the swap would not make a false statement."""
    words = {w for w in re.findall(r"[a-z]{4,}", name.lower())}
    return bool(words & set(re.findall(r"[a-z]{4,}", sentence.lower())))


def _parenthetical(sentence, start, end):
    """True when the span sits inside a short bracketed aside, such as the abbreviation in "feed-forward (FFN)": swapping it would pair the spelled-out term with another concept's name."""
    opened, closed = sentence.rfind("(", 0, start), sentence.find(")", end)
    return opened != -1 and closed != -1 and ")" not in sentence[opened:start] and "(" not in sentence[end:closed] and len(sentence[opened + 1:closed].split()) <= 4


_NOT_CONTENT = re.compile(r"^\W*(?:[A-Z]?\d+(?:\.\d+)*\.?\s+)?(?:front matter|author contributions?|contributions|acknowledge?ments?|funding|references|bibliography)\b", re.IGNORECASE)
_LEAD_IN = re.compile(r"^(?:[^\s:]+\s+){0,5}[^\s:]+:(?:\s|$)")  # "Reward Modelling Phase: ..." , "Reward Model: The core RL ...": a run-in label, not a statement


def metadata_sentence(session, passage):
    """True when a passage is not paper content a learner should be quizzed on: it sits in front matter, author contributions, acknowledgements, funding or references, it carries
    the paper's title or an author's name (a title or byline line), or it opens with a run-in "Label:" lead-in."""
    sentence = " ".join(str(passage.get("sentence") or "").split())
    if _NOT_CONTENT.search(str(passage.get("section") or "")) or _LEAD_IN.search(sentence):
        return True
    words = sentence.split()
    if len(words) > 3 and words[1][:1].isupper() and words[0].lower().strip(",.") in [w.lower().strip(",.") for w in words[2:6]]:
        return True  # "Fine-tuning For fine-tuning, we use ...": a run-in paragraph heading without a colon
    metadata = getattr(getattr(session, "paper", None), "metadata", None)
    title = " ".join(str(getattr(metadata, "title", "") or "").split()).lower()
    plain = sentence.lower()
    if len(title) >= 12 and (title in plain or (":" in title and len(title.split(":", 1)[1].strip()) >= 12 and title.split(":", 1)[1].strip() in plain)):
        return True
    authors = [a.strip() for a in re.split(r",|;|\band\b", str(getattr(metadata, "author", "") or "")) if len(a.strip().split()) >= 2]
    return any(re.search(rf"(?<![A-Za-z]){re.escape(a)}(?![A-Za-z])", sentence) for a in authors)


def _cased(name, span, at_start, text=""):
    """`name` written in the case of the span it replaces, so the swap is not given away by capitals: a lower-case span takes a lower-case name (acronyms and words with inner
    capitals or digits kept, "GPT-3", "LoRA"), a capitalised span at the sentence start a capitalised first letter; a Title-Case span keeps the name's own case. None when the span is an
    acronym (all capitals): a spelled-out name in its place would stand out, so the sentence is not used."""
    if (span.isupper() and len(span) >= 2) or (" " not in span and any(c.isupper() for c in span[1:])):  # "GQA", "MoE", "LoRA": an acronym-like span
        return None
    if span.lower().endswith("ed") and not name.lower().endswith("ed"):  # "fine-tuned from": a verb form, which a concept name cannot replace grammatically
        return None

    def proper(part):  # the paper writes the word only with a capital, mid-sentence too ("Bradley-Terry"): a name, kept as it is
        return bool(text) and part[:1].isupper() and not re.search(rf"(?<![A-Za-z]){re.escape(part.lower())}(?![a-z])", text) and bool(re.search(rf"[a-z,] {re.escape(part)}", text))

    def lower(part):
        return part if (part.isupper() and len(part) >= 2) or any(c.isdigit() for c in part) or any(c.isupper() for c in part[1:]) or proper(part) else part.lower()

    if span.islower() or (at_start and span[:1].isupper() and span[1:].islower()):
        text = " ".join(word if proper(word) else "-".join(lower(part) for part in word.split("-")) for word in name.split(" "))  # "Fine-Tuning" -> "fine-tuning", "GPT-3" kept
        return text[:1].upper() + text[1:] if at_start else text
    return name


def _claims(session, evidence):
    """True/false questions: a verified sentence as written (true) or with its concept's term replaced by another detected concept (false), alternating down the concept list."""
    names = [item["concept"] for item in evidence]
    paper = getattr(session, "paper", None)
    roles = (getattr(session, "report", None) or {}).get("concept_roles") or {}
    own = " ".join([getattr(getattr(paper, "metadata", None), "title", "") or "", *(name for name, role in roles.items() if isinstance(role, dict) and role.get("role") == "contribution")]).lower()
    # the paper's own contribution (its title, the concepts it contributes): swapping it into a sentence about another method makes a self-referential claim, not a false one
    made: list[Any] = []
    used: set[str] = set()  # sentences already served: one evidence sentence listed under two concepts makes at most one item, so ids stay unique and a sentence never sits beside its altered copy
    for position, item in enumerate(evidence):
        for passage in item.get("passages", []):
            sentence, term = " ".join(passage["sentence"].split()), passage.get("matched_term") or ""
            if (_cloze(passage) is None or len(term) < 3 or len(made) >= MAX_CLAIMS or not stands_alone(sentence) or sentence.lower() in used or passage["passage_id"] in used
                    or metadata_sentence(session, passage)):
                continue
            truthy = len(made) % 2 == 0
            prompt = sentence
            if not truthy:
                other = next((n for n in names if n != item["concept"] and n.lower() not in sentence.lower() and n.lower() not in own and not _linked(item["concept"], n) and not _overlaps(n, sentence)), None)
                pattern = re.compile(rf"(?<![A-Za-z0-9-]){re.escape(term)}(?![A-Za-z0-9-])", re.IGNORECASE)  # a hyphen joins a compound: "GPT" in "GPT-3", "attention" in "self-attention" is not the term
                inside = [m.span() for n in names if n != item["concept"] for m in re.finditer(rf"(?<![A-Za-z0-9-]){re.escape(n)}(?![A-Za-z0-9-])", sentence, re.IGNORECASE)]
                found = [m for m in pattern.finditer(sentence) if not any(a <= m.start() and m.end() <= b for a, b in inside)]  # "attention" inside "grouped-query attention" names another concept
                if other is None or len(found) != 1 or len(pattern.findall(sentence)) != 1 or sentence[found[0].end():].lstrip().startswith("(") or _parenthetical(sentence, *found[0].span()):  # a term followed by its abbreviation "(SMoE)" would be swapped for a name the abbreviation still contradicts
                    continue
                swapped = _cased(other, found[0].group(0), found[0].start() == 0, " ".join(" ".join(page.text.split()) for page in getattr(paper, "pages", []) or []))
                if swapped is None:
                    continue
                prompt = sentence[:found[0].start()] + swapped + sentence[found[0].end():]
            used.update((sentence.lower(), passage["passage_id"]))
            made.append({"question_id": f"claim~{passage['passage_id']}:1", "concept": item["concept"], "kind": "claim", "prompt": f"True or false (answer true or false): {prompt}",
                         "answer": "true" if truthy else "false", "quotation": passage["sentence"], "page_number": passage.get("page_number"), "section": passage.get("section"),
                         "passage_id": passage["passage_id"], "aliases": []})
            break
    return made


def _shown(equation, limit=200):
    """The equation as the prompt shows it: the readable rendering (fraction bars and spacing repaired) where there is one, else the expression as read; a long one is cut after a whole token and marked."""
    text = " ".join((getattr(equation, "rendered", "") or equation.expression).split())
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0] if " " in text[:limit] else text[:limit]
    return cut.rstrip() + " …"


def _equations(session):
    from backend.parsing.math_subtopics import subtopics_of
    from backend.parsing.equation_structure import is_reliable

    made: list[Any] = []
    for equation in session.paper.equations:
        if not is_reliable(equation) or len(made) >= MAX_EQUATIONS or not equation.page_number:
            continue  # a garbled reading is not a fair thing to ask a learner to read
        matches = [(subject, matched) for _, subject, matched, _ in subtopics_of(equation.expression) if subject in MATH_SUBJECTS]
        if not matches:
            continue
        subject, matched = matches[0]  # the primary (first) match is the answer; every subject the equation matches is a right answer, so none of them may be a distractor
        detected = {s for s, _ in matches}
        pool = [x for x in MATH_SUBJECTS if x not in detected]
        if len(pool) < 3:
            continue  # too few subjects the equation does not use: no unambiguous question
        others = sorted(pool, key=lambda x: _rank(equation.equation_id, x))[:3]
        options = sorted([subject, *others], key=lambda x: _rank(equation.equation_id, "order", x))
        tag = f"({equation.tag}) " if equation.tag else ""
        made.append({"question_id": f"equation~{equation.equation_id}:1", "concept": subject, "kind": "equation",
                     "prompt": f"Equation {tag}on page {equation.page_number} reads: {_shown(equation)} Which subject do you need to read it: {', '.join(options)}?", "cue": matched,
                     "answer": subject, "quotation": " ".join(equation.expression.split()), "page_number": equation.page_number, "section": equation.section,
                     "passage_id": f"equation-{equation.equation_id}", "aliases": []})
    return made


def _ordering(session):
    """Method-step questions: three consecutive sentences of one paragraph, shown shuffled, to be put back in the paper's order."""
    from backend.prerequisites.missing_prerequisite_analyzer import section_role

    made: list[Any] = []
    for paragraph in session.paper.paragraphs:
        if len(made) >= MAX_ORDER or paragraph.page_number is None or section_role(paragraph.section_title or "") != "instructional":
            continue
        sentences = [" ".join(x.split()) for x in split_sentences(" ".join((paragraph.content or "").split()))]
        for start in range(len(sentences) - 2):
            trio = sentences[start:start + 3]
            if all(40 <= len(x) <= 260 and sum(c.isdigit() for c in x) < 0.1 * len(x) and not _HYPHEN_RESIDUE.search(x) for x in trio) and all(_on_page(session, x, paragraph.page_number) for x in trio):
                order = sorted(range(3), key=lambda i: _rank(paragraph.paragraph_id, start, i))
                if order == [0, 1, 2]:
                    order = [1, 2, 0]
                letters = "ABC"
                shown = "  ".join(f"{letters[k]}. {trio[order[k]]}" for k in range(3))
                answer = " ".join(letters[order.index(i)] for i in range(3))  # which shown letter holds the first, second and third sentence
                made.append({"question_id": f"order~{paragraph.paragraph_id}-{start}:1", "concept": READING_PRACTICE, "kind": "order",
                             "prompt": f"Put these three sentences from section {paragraph.section_title} in the order the paper gives them. Answer with the letters, for example B A C. {shown}",
                             "answer": answer, "quotation": " ".join(trio), "page_number": paragraph.page_number, "section": paragraph.section_title, "passage_id": f"order-{paragraph.paragraph_id}-{start}",
                             "aliases": []})
                break
    return made


def build_comprehension(session):
    """Questions that test understanding beyond recall, each answerable from a verbatim quotation (or the printed equation) with its page and section: true/false claims, equation-to-subject
    questions and method-step ordering. [] kinds the paper cannot support are simply absent; ids start with claim~, equation~ or order~."""
    evidence = (getattr(session, "report", None) or {}).get("concept_evidence") or []
    made, ids = [], set()
    for question in [*_claims(session, evidence), *_equations(session), *_ordering(session)]:
        if question["question_id"] not in ids:  # an id names one item: find() would otherwise grade an answer against the first item that carries it
            ids.add(question["question_id"])
            made.append(question)
    return made


def find(session, identifier):
    for number, question in enumerate([*build(session), *build_comprehension(session)], start=1):
        if question["question_id"] == str(identifier):
            return number, question
    return None, None


def _letters(text):
    return " ".join(re.findall(r"[a-c]", str(text).lower())) if re.fullmatch(r"[\sA-Ca-c,;>\-]*", str(text)) else ""


def check(question, typed):
    """Whether a typed attempt is the answer to this question, by its kind: true/false (true, t, yes), the three letters in order, a subject name, or the term (or one of its aliases)."""
    typed = str(typed or "").strip()
    if not typed:
        return False
    kind = question.get("kind", "cloze")
    if kind == "claim":
        return {"true": "true", "t": "true", "yes": "true", "false": "false", "f": "false", "no": "false"}.get(typed.lower()) == question["answer"]
    if kind == "order":
        return _letters(typed) == question["answer"].lower()
    if kind == "equation":
        return " ".join(typed.lower().split()) == question["answer"].lower()
    return matches(typed, question["answer"], question.get("aliases", ()))


_DASHES = re.compile(r"[\s\-\u2010-\u2015\u2212\uFE58\uFE63\uFF0D]+")  # every hyphen and dash, and the minus sign, typed between the words of a term
_ARTICLE = re.compile(r"^(?:the|an|a)\s+")


def matches(typed, answer, aliases=()):
    """Whether a typed attempt is the answer or one of its registry aliases: case, spacing, hyphens of any kind (the en dash of "Bradley–Terry"), a leading article ("the Bradley-Terry
    model"), a compound written as one word ("crossentropy") and a plural ("model" and "models") do not matter. A plural counts only when the shorter word has at least four letters, so
    "bias" is never "bia" (the old trailing-"s" stripping made them equal). Every word of the answer is still needed: "Bradley Terry" is not "Bradley-Terry model"."""
    def plain(text):
        text = _DASHES.sub(" ", str(text)).strip().lower()
        return " ".join(_ARTICLE.sub("", text).split()) or " ".join(text.split())

    def one(a, b):
        if a == b:
            return True
        short, long = sorted((a, b), key=len)
        return len(short) >= 4 and long in (short + "s", short + "es")

    def same(a, b):
        return one(a, b) or one(a.replace(" ", ""), b.replace(" ", ""))

    attempt = plain(typed)
    return bool(attempt) and any(same(attempt, plain(candidate)) for candidate in (answer, *aliases))


CONFIDENCE = ("low", "medium", "high")


# Evidence classes of paper items that test something other than the concept they name: telling which subject an equation's notation belongs to is recognition, not knowledge of
# that subject. Such answers are checked, kept in the session and shown, but quiz_session leaves them out of progress, and they are never graded evidence for mastery_model, the
# adaptive plan or the learner profile.
# Putting a paragraph's sentences back in order is reading practice: it is about no concept, so it is filed under READING_PRACTICE (never the section heading, which is not a concept).
EVIDENCE_CLASS = {"equation": "recognition", "order": "reading"}
READING_PRACTICE = "Reading practice"


def evidence_class(question):
    """The evidence class of a question: "recognition" (or another EVIDENCE_CLASS value) when its answer is not evidence about its concept, None for ordinary concept evidence."""
    return EVIDENCE_CLASS.get(question.get("kind", "cloze"))


def assessed(session, identifier):
    """Whether the question already has an assessed answer in the session (graded evidence, or a checked answer of a non-evidence class)."""
    return any(a.get("question_id") == identifier and (a.get("graded") or a.get("assessed")) for a in getattr(session, "quiz_attempts", []))


def was_revealed(session, identifier):
    """Whether the answer of the question was shown (revealed now, or recorded after a reveal): it can no longer be assessed."""
    return identifier in getattr(session, "quiz_pending", {}) or any(a.get("question_id") == identifier and a.get("revealed") for a in getattr(session, "quiz_attempts", []))


def grade(session, identifier, attempt, confidence):
    """Check the learner's answer to a paper question BEFORE anything is revealed, record it as an assessed attempt (graded, correct, confidence, kind "paper") and return the verdict with the
    quotation, page and section. QuizError for an unknown question, a bad confidence or an empty answer, a question already assessed, or one whose answer was already shown."""
    from .quiz_session import QuizError

    _, question = find(session, identifier)
    if question is None:
        raise QuizError("unknown", f"There is no paper question {identifier!r}.", "Use a question_id from GET /paper-quiz.")
    identifier = question["question_id"]
    if confidence not in CONFIDENCE:
        raise QuizError("outcome", f"confidence must be one of {', '.join(CONFIDENCE)}, not {confidence!r}.", "Send the learner's confidence: low, medium or high.")
    if not str(attempt or "").strip():
        raise QuizError("outcome", "An answer is required to assess a question.", "Send what the learner answered in `attempt`.")
    if assessed(session, identifier):
        raise QuizError("state", f"Question {identifier!r} was already assessed in this session.", "Each question is assessed once; ask for another.")
    if was_revealed(session, identifier):
        raise QuizError("state", f"The answer to {identifier!r} was already shown, so it can no longer be assessed.", "Answer a question before revealing it; try another question.")
    correct = check(question, attempt)
    evidence = evidence_class(question)
    session.quiz_attempts.append({"question_id": identifier, "concept": question["concept"], "outcome": "knew" if correct else "missed", "revealed": False, "graded": evidence is None, "correct": correct,
                                  **({"evidence": evidence, "assessed": True} if evidence else {}), "format": {"claim": "true_false", "order": "ordering"}.get(question.get("kind"), "typed"),
                                  "confidence": confidence, "chosen": str(attempt).strip()[:200], "kind": "paper", "at": spaced_review.stamp(spaced_review.now())})
    return {"question_id": identifier, "concept": question["concept"], "correct": correct, "confidence": confidence, "answer": question["answer"], "quotation": question["quotation"],
            "page_number": question["page_number"], "section": question["section"], "evidence": evidence or "assessed", **({"cue": question["cue"]} if question.get("cue") else {})}


def conceal(prompt, forms):
    """A stored cloze prompt with every visible form of its answer replaced by the blank (whole words; case, hyphens and spacing aside): an item recorded before the leak checks
    must not show its own answer when spaced review serves it again."""
    text = str(prompt)
    for form in sorted(forms, key=len, reverse=True):
        words = re.findall(r"[A-Za-z0-9]+", form)
        if not words:
            continue
        pattern = r"[\s\-\u2010-\u2015/]+".join(re.escape(w) for w in words)
        flags = 0 if len(form) == 2 and form.isupper() else re.IGNORECASE
        text = re.sub(rf"(?<![A-Za-z0-9]){pattern}s?(?![A-Za-z0-9])", BLANK, text, flags=flags)
    return text
