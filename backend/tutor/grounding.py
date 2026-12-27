"""Deterministic grounding checks for a model-written tutor answer: the answer must cite the evidence passages it was given, every cited passage id
and quotation must match the stored passage exactly, and no number in the answer may come from nowhere. Nothing here calls a model; a citation is
never trusted because the model supplied it."""
from typing import Any
import json
import re

import math
import os

from backend.concepts.concept_registry import ConceptRegistry
from backend.evidence import _pattern, build_evidence, figure_text, passage_id, quotable_sentences

from .tutor_provider import ProviderError

MAX_EVIDENCE, PER_CONCEPT = 6, 2
MIN_QUOTE_CHARS, MAX_CITATIONS = 12, 6
_NUMBER = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)*")
_SPACES = re.compile(r"\s+")


def _norm(text):
    return _SPACES.sub(" ", str(text)).strip()


MIN_COVERAGE, MAX_SEARCH = 0.4, 4


def hybrid_search(paper, question, limit):
    from backend.retrieval import hybrid_search as search

    return search(paper, question, limit)


def _acronyms(question):
    return [word.lower() for word in re.findall(r"\b[A-Z]{2,6}s?\b", question)]  # "KL", "DPO": short, but they are the topic


def _bag(text):
    from backend.session.context_retriever import _stem

    return {_stem(word) for word in re.findall(r"[a-z][a-z\-]+", text.lower())}


def named_concepts(paper_concepts, question):
    """The detected concepts a question names, by the concept's name or any alias ("What is DPO?" names Direct Preference Optimization), in the paper's order."""
    registry = {c.name: c for c in ConceptRegistry().all()}
    question = without_versioned_models(question)
    return [name for name in paper_concepts if name in registry and _pattern(registry[name]).search(question)]


PERVASIVE_SHARE = 0.1  # an acronym found in more than this share of a paper's sentences is the paper's own subject (DPO in the DPO paper), not what a question about it asks for
COUNT_SHARE = 0.5  # extra coverage for a sentence that writes a number right before a term of a "how many" question


def pervasive(concept, sentences):
    """True when a concept is the paper's own subject: its name or an alias occurs in more than PERVASIVE_SHARE of the paper's sentences (DPO in the DPO paper). A question that names it then asks about
    something else of the paper ("What learning rate did DPO use?"), so its spelled-out name must not pull every sentence that restates the method to the top."""
    pattern = _pattern(concept)
    return bool(sentences) and sum(bool(pattern.search(s)) for s in sentences) > PERVASIVE_SHARE * len(sentences)


def answerable_section(section):
    """False for the parts of a paper that never answer a question about its content: the front matter (title, authors, e-mail addresses) and the bibliography."""
    from backend.prerequisites.missing_prerequisite_analyzer import _BIBLIOGRAPHY, _title

    return (section or "").strip().lower() != "front matter" and not _BIBLIOGRAPHY.match(_title(section))


def search_evidence(paper, question, limit=MAX_SEARCH):
    """Quotable sentences (see evidence.quotable_sentences) that answer a question without naming a concept, found by their words: the question's content terms (and the
    spelled-out names of the concepts it names by an acronym) weighted by how rare they are in the paper; a sentence needs at least MIN_COVERAGE of that weight and a term that
    is not everywhere. Best first, ties in paper order. Returns the same passage dictionaries as build_evidence, so a model's citations of them are checked the same way."""
    from backend.session.context_retriever import _stem, _terms

    registry = {c.name: c for c in ConceptRegistry().all()}
    named = [name for name, concept in registry.items() if _pattern(concept).search(question)]
    query = {_stem(term) for term in [*_terms(question), *_acronyms(question)]}
    candidates = quotable_sentences(paper)  # every sentence counts for the term statistics; captions and figure labels are only never returned (below)
    bags = [_bag(sentence) for _, _, _, _, sentence, _ in candidates]
    total = len(bags)
    for name in named:
        if not pervasive(registry[name], [c[4] for c in candidates]):
            query |= {_stem(term) for term in _terms(name)}
    if not query or not candidates:
        return []
    frequency = {term: sum(term in bag for bag in bags) for term in query}
    spelled = {_stem(term) for term in _acronyms(question) if frequency.get(_stem(term), 0) <= total * PERVASIVE_SHARE}
    weight = {term: (math.log((total + 1) / (frequency[term] + 0.5)) + 1) * (2.5 if term in spelled else 1.0) for term in query}  # an acronym is the topic, unless it is the paper's own subject and in every other sentence
    from backend.retrieval import _COUNTED, _NUMERIC_QUESTION

    numeric = bool(_NUMERIC_QUESTION.search(question))
    whole, scored = sum(weight.values()), []
    for index, ((_, _, _, section, sentence, number), bag) in enumerate(zip(candidates, bags)):
        if not answerable_section(section) or figure_text(sentence):  # prose only (see evidence.figure_text)
            continue
        matched = query & bag
        coverage = sum(weight[term] for term in matched) / whole
        if numeric and coverage and any(_stem(word.lower()) in matched for word in _COUNTED.findall(sentence)):
            coverage += COUNT_SHARE  # "How many groups ...?" is answered by "We selected 8 groups"
        if coverage >= MIN_COVERAGE and any(frequency[term] <= max(1, total / 4) for term in matched):
            scored.append((-coverage, index, section, sentence, number))
    scored.sort(key=lambda item: item[:2])
    result = []
    for _, _, section, sentence, number in scored[:limit]:
        result.append({"passage_id": passage_id(section, sentence), "sentence": sentence, "page_number": number, "section": section, "concepts": named_concepts(
            [c.name for c in getattr(paper, "concepts", []) or []], sentence)})
    return result


def select_evidence(paper, concept_names, question=None):
    """The evidence passages (see backend.evidence) for a question: for the concepts it names at most PER_CONCEPT each and, when it names none or they have too little, sentences
    found by their words (search_evidence); MAX_EVIDENCE in all, none repeated. Every passage is a stored, verifiable quotation."""
    found = build_evidence(paper, limit=PER_CONCEPT)
    chosen: list[Any] = []
    seen = set()

    def add(passages):
        for passage in passages:
            if passage["passage_id"] not in seen and len(chosen) < MAX_EVIDENCE:
                seen.add(passage["passage_id"])
                chosen.append(passage)

    if question:  # the passages that match the question's own words come first, even when the question names a concept: the concept's first sentences answer "what is X", not "why does X work"
        add(hybrid_search(paper, question, MAX_SEARCH) if os.environ.get("PREREQAI_RETRIEVAL", "hybrid") != "lexical" else search_evidence(paper, question))
    for name in dict.fromkeys(concept_names):
        add(found.get(name, []))
    return chosen


def verify(raw, answer, evidence, known_text=""):
    """The verified citations of a model reply, [{passage_id, quote, sentence, page_number, section}] taken from the stored passages, or
    ProviderError("ungrounded", why). Checks, in order: a non-empty citation list; every passage id is one that was supplied; every quotation (at
    least MIN_QUOTE_CHARS characters, whitespace ignored) is a verbatim part of that stored passage; every number of the answer appears in a cited
    passage or in `known_text` (the question and the facts supplied); finally each claim of the answer is checked against the cited passages (claim_support.check)."""
    try:
        data = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip()))
    except ValueError:
        raise ProviderError("ungrounded", "the reply could not be checked against the paper.") from None
    claimed = data.get("citations") if isinstance(data, dict) else None
    if not isinstance(claimed, list) or not claimed:
        raise ProviderError("ungrounded", "the answer cites no passage of the paper.")
    stored = {passage["passage_id"]: passage for passage in evidence}
    verified, seen = [], set()
    for item in claimed[:MAX_CITATIONS * 2]:
        identifier, quote = (item.get("passage_id"), item.get("quote")) if isinstance(item, dict) else (None, None)
        if not isinstance(identifier, str) or identifier not in stored:
            raise ProviderError("ungrounded", f"the answer cites a passage that was not supplied ({str(identifier)[:30]!r}).")
        if not isinstance(quote, str) or len(_norm(quote)) < MIN_QUOTE_CHARS or _norm(quote) not in _norm(stored[identifier]["sentence"]):
            raise ProviderError("ungrounded", f"a quotation attributed to passage {identifier} is not in that passage.")
        if (identifier, _norm(quote)) not in seen:
            seen.add((identifier, _norm(quote)))
            passage = stored[identifier]
            verified.append({"passage_id": identifier, "quote": _norm(quote), "sentence": passage["sentence"], "page_number": passage["page_number"],
                             "section": passage["section"]})
    from . import claim_support

    support = _norm(" ".join([known_text, *(c["sentence"] for c in verified)]))
    stated = claim_support._stated_values(support)
    written = [(m.span(), claim_support._value(m), claim_support._kilo(m)) for m in claim_support._NUMBER.finditer(_norm(answer)) if m.group("d")]  # 1.5 million, 1,500,000 and 1.5M are one value
    for found in _NUMBER.finditer(_norm(answer)):
        number = found.group(0)
        if re.search(rf"(?<![\w.]){re.escape(number)}(?![\w]|[.,]\d)", support):
            continue
        value, kilo = next(((v, k) for (a, b), v, k in written if a <= found.start() < b), (None, False))
        if value is None or not any(claim_support.same_number(value, kilo, v) for v in stated):
            raise ProviderError("ungrounded", f"the answer states {number}, which no cited passage supports.")

    failed = [item for item in claim_support.assess(answer, [c["sentence"] for c in verified], known_text) if item["verdict"] != claim_support.SUPPORTED]  # every claim must follow from the passages it cites (rule-based, not entailment: see claim_support)
    if failed:
        first = next((item for item in failed if item["verdict"] == claim_support.CONTRADICTED), failed[0])  # a contradiction is reported before a mere lack of evidence
        raise ProviderError("ungrounded", f"the answer makes a claim the cited passages do not support ({first['verdict']}): {first['reason']}", verdict=first["verdict"])
    return verified[:MAX_CITATIONS]


RARE_ANCHOR = 2  # sentences: a word of the question this rare in the paper is no sign that the paper is about the question


_FRONT = re.compile(r"^\W*front matter\b", re.IGNORECASE)
_EMAIL = re.compile(r"[\w.{},-]+@[\w-]+\.[\w.-]+")


def front_matter(paper, passage):
    """True when a passage is the paper's front matter rather than its content: the "Front Matter" section, or a sentence that carries an e-mail address, the paper's title or an
    author's name (a title and byline line). Such a line is never evidence for an answer."""
    sentence = " ".join(str(passage.get("sentence") or "").split())
    if _FRONT.search(str(passage.get("section") or "")) or _EMAIL.search(sentence):
        return True
    metadata = getattr(paper, "metadata", None)
    title = " ".join(str(getattr(metadata, "title", "") or "").split()).lower()
    if len(title) >= 12 and any(len(part) >= 12 and part in sentence.lower() for part in (title, *title.split(":", 1)[1:])):
        return True
    authors = [a.strip() for a in re.split(r",|;|\band\b", str(getattr(metadata, "author", "") or "")) if len(a.strip().split()) >= 2]
    return any(re.search(rf"(?<![A-Za-z]){re.escape(a)}(?![A-Za-z])", sentence) for a in authors)


_AUX = r"(?:is|are|was|were|do|does|did|has|have|had|can|could|will|would|should|may|might|must)"
_SUBJECT_PATTERNS = (  # where a question names the thing it asks about: "how many X are ...", "which/what X is ...", "what is the X of/used ...", "how is the X trained"
    re.compile(rf"^\s*how\s+(?:many|much)\s+(?P<np>.+?)\s+{_AUX}\b", re.IGNORECASE),
    re.compile(rf"^\s*(?:which|what)\s+(?!{_AUX}\b)(?P<np>.+?)\s+{_AUX}\b", re.IGNORECASE),
    re.compile(rf"^\s*(?:which|what)\s+{_AUX}\s+(?:the|a|an)\s+(?P<np>.+?)(?:\s+(?:of|in|for|used|that|which|when|by|on|with|to)\b|\s*\?|\s*$)", re.IGNORECASE),
    re.compile(rf"^\s*how\s+{_AUX}\s+(?:the|a|an)\s+(?P<np>.+?)\s+[a-z]+(?:ed|en)\b", re.IGNORECASE),
)
_MEASURE = frozenset("number numbers size sizes value values amount type types kind kinds rate rates count degree level form way ways part parts set proportion fraction percentage share ratio".split())  # what is asked of the subject, not the subject


RARE_SUBJECT = 2  # a subject word in at most this many of the paper's sentences must also be in a passage the search returns, or the paper does not speak to it


def subject_words(question):
    """The words of the noun phrase a question asks about ("experts" in "Which experts are selected for each token?", "discriminator" in "How is the discriminator trained?"); [] when the
    question names none this can read. Its verbs ("selected", "trained", "used") and what is asked of the subject ("number", "size", "value") are never among them."""
    for pattern in _SUBJECT_PATTERNS:
        match = pattern.search(question)
        if match:
            break
    else:
        return []
    phrase = re.split(r"\b(?:the|a|an|this|that|these|those|its|their|our|your)\b", match.group("np"), flags=re.IGNORECASE)[-1]
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z\-]*", phrase) if w.lower() not in _MEASURE and w.lower() not in ("of", "per", "each", "every", "and", "or")]
    return words if len(words) <= 4 else []


# A setting a question asks the value of: a word and the kind of quantity it names ("batch size", "learning rate", "context length", "weight decay", "window size"). Size, length, window and
# len are one kind (papers write "context size of 32k" and "context_len 32768"); a sentence stating the value must name the setting itself, not only one of its two words.
_SETTING_HEADS = {"size": "size", "sizes": "size", "length": "size", "lengths": "size", "len": "size", "window": "size", "rate": "rate", "rates": "rate", "decay": "decay", "dimension": "dim", "dim": "dim",
                  "dimensions": "dim", "count": "count"}
_SETTING_ASKED = re.compile(r"^\s*(?:what|which|how\s+(?:large|big|long))\b.*\b(?P<mod>[a-z][a-z]+)[\s_-]+(?P<head>" + "|".join(sorted(_SETTING_HEADS, key=len, reverse=True)) + r")\b", re.IGNORECASE)
_NOT_SETTING = frozenset("the a an is are was what which of this that its their our used use".split())  # the last pair counts: "sliding window size" asks for the window size


def asked_setting(question):
    """(word, kind) of the setting a value question asks about ("What is the batch size?" -> ("batch", "size")), or None."""
    found = _SETTING_ASKED.search(str(question or ""))
    if not found or found.group("mod").lower() in _NOT_SETTING:
        return None
    return found.group("mod").lower(), _SETTING_HEADS[found.group("head").lower()]


def names_setting(sentence, setting):
    """True when `sentence` names the setting itself: its word directly followed by a word of the same kind, hyphenated, spaced, joined or with an underscore ("batch size", "batch-size",
    "batchsize", "context_len", "context window"; "vocabulary size" in "vocab_size")."""
    word, kind = setting
    heads = [h for h, k in _SETTING_HEADS.items() if k == kind]
    stem = re.escape(word[:5]) + r"[a-z]*" if len(word) > 5 else re.escape(word)  # "vocabulary size" is the table row "vocab_size"
    return bool(re.search(rf"\b{stem}[\s_-]*(?:{'|'.join(heads)})\b", str(sentence), re.IGNORECASE))


def _subject_terms(word):
    from backend import retrieval

    return [word.lower()] if "-" in word else (retrieval._tokens(word) or [retrieval._stem_word(word)])  # a compound ("key-value") must occur as itself, not as its parts


def absent_subject(paper, question, frequency):
    """The subject words (subject_words) that no sentence of the paper has, as a stem, through a synonym (retrieval.SYNONYMS) or in the paper's own spelling of a compound; [] when all occur.
    verified_passages abstains when all of them are absent; a subject that occurs only rarely is left to _speaks_to."""
    from backend import retrieval

    groups = [{retrieval._stem_word(w) for w in group} for group in retrieval.SYNONYMS]
    missing, text = [], None
    for word in subject_words(question):
        terms = _subject_terms(word)
        if any(frequency.get(t) for t in terms) or any(frequency.get(o) for t in terms for group in groups if t in group for o in group):
            continue
        if "-" in word:  # a compound the paper writes split at a line end, with a space or closed up ("pre-\ntraining", "pre training", "pretraining")
            text = text if text is not None else re.sub(r"[\s\-]+", "", " ".join(getattr(page, "text", "") for page in getattr(paper, "pages", []) or []).lower())
            if word.lower().replace("-", "") in text:
                continue
        missing.append(word)
    return missing


# A request for something one paper reports ("What is the learning rate used in DPO?", "What is the value of beta?") as opposed to a request for what a concept is ("What is attention?"): it names a value,
# a setting or an experiment, in the words papers use for them. The built-in definition answers the second kind; for the first the paper's own sentences are the answer.
_PAPER_VALUE = re.compile(r"\b(?:used|uses|using|employed|chosen|selected|adopted|reported|configured|set (?:to|at)|value of|values of|settings? of|in (?:the|our|their|these|this) (?:experiments?|paper|study|evaluation|training)|"
                          r"hyper-?parameters?|learning rate|batch size|optimi[sz]er|temperature|number of|how (?:many|much|large|long))\b", re.IGNORECASE)


_SETTING = re.compile(r"\b(?:learning rate|batch size|optimi[sz]er|hyper-?parameters?|temperature|coefficient|values? of|set (?:to|at))\b", re.IGNORECASE)  # a named setting: a number in a sentence that names its subject is the value asked for


# "What is the beta of DPO?", "What is the dropout rate for Mixtral?": a named setting asked of a named method or model (a capitalised name after of/for/in) is a request for what the paper reports, whatever the setting's wording; "What is dropout?" is still a
# request for the concept. Greek-letter names are spelled out as papers' readers type them.
_SETTING_OF_ENTITY = re.compile(r"\b(?:beta|alpha|gamma|lambda|epsilon|weight decay|warm-?up(?: steps)?|dropout(?: rate)?|context (?:length|size|window)|vocabulary size|hidden (?:size|dimension)|embedding (?:size|dimension)|number of (?:layers|heads|experts|parameters)|sequence length|max(?:imum)? length)\s+(?:of|for|in|used (?:by|in|for))\s+(?:the\s+)?(?-i:[A-Z0-9])", re.IGNORECASE)
_NAMED_ENTITY_AFTER = re.compile(r"\b(?:of|for|in|by)\s+(?:the\s+)?(?-i:[A-Z][\w\-]*)")  # "for DPO", "of Mixtral": the value is asked of a named thing


def asks_of_a_named_entity(question):
    """True for a request for a paper-reported value that names the method or model it is asked of ("What is the batch size for DPO?"): when the paper has no sentence for it, the answer is an abstention, never the definition of that method."""
    text = question or ""
    return asks_for_paper_value(text) and bool(_NAMED_ENTITY_AFTER.search(text))


def asks_for_paper_value(question):
    """True when `question` asks for a value or setting a paper reports rather than for the definition of a concept."""
    from backend import retrieval

    text = question or ""
    return not re.search(r"\bused for\s*\??\s*$", text, re.IGNORECASE) and bool(_PAPER_VALUE.search(text) or _SETTING_OF_ENTITY.search(text) or retrieval._NUMERIC_QUESTION.search(text))  # "What is X used for?" asks a purpose, which a definition answers


from backend.evidence import row_words  # noqa: E402


_ASKING_VERBS = "evaluated evaluate evaluates tested test tests measured measure measures compared compare compares reported report reports assessed assess benchmarked examined"
_ASKING_VERB_PHRASE = re.compile(r"\b(?P<aux>is|are|was|were|been|be|being)\s+(?:" + "|".join(w for w in _ASKING_VERBS.split() if w.endswith("ed")) + r")\b", re.IGNORECASE)


def _without_asking_verb(question):
    """The question without the passive verb that only asks how the subject was studied ("Which languages are tested?" -> "Which languages are?"): the verb pulls a search towards "test set"
    sentences instead of the one that names the languages. A noun use ("Which test sets are used?") and an active verb are kept; a question that is nothing but the verb is left whole."""
    stripped = _ASKING_VERB_PHRASE.sub(lambda match: match.group("aux"), question)
    return stripped if stripped != question and re.search(r"[A-Za-z]{3,}", _ASKING_VERB_PHRASE.sub("", question)) else question


_REPORTS_A_RESULT = re.compile(r"\b(?:outperform\w*|evaluat\w*|benchmark\w*|compar\w*|measur\w*|test(?:s|ed|ing)?|scores?|accuracy|results?|performance|perform(?:s|ed)?|surpass\w*|"
                               r"match(?:es|ed)?|beats?|exceeds?)\b", re.IGNORECASE)


def _speaks_to(passages, question, frequency):
    """False when a subject word is rare in the paper (RARE_SUBJECT) and no returned passage says the rest of the question about the subject (a subject word and another question term in
    one sentence): the passages share only the question's other words, or name the subject in passing ("Mixture-of-Experts" in a citation)."""
    words = [w for w in subject_words(question) if max((frequency.get(t, 0) for t in _subject_terms(w)), default=0) > 0]  # a word the paper never has is the reader's own (absent_subject decides when all are)
    if not words or not any(max((frequency.get(t, 0) for t in _subject_terms(w)), default=0) <= RARE_SUBJECT for w in words):
        return True
    from backend import retrieval

    subject = {t for w in words for t in _subject_terms(w)}
    others = set(retrieval._tokens(question)) - subject  # the rest of what the question asks ("selected", "token"): a passage must say it about the subject
    asked = others & set(retrieval._tokens(_ASKING_VERBS))  # "Which languages are evaluated?" (24 Dec 2026): a sentence that reports a result on the subject ("outperforms ... on 4
    # languages") answers how it was evaluated without repeating the question's verb
    for passage in passages:
        terms = set(retrieval._tokens(passage["sentence"]))
        if passage.get("kind") == "table_row":
            terms |= set(retrieval._tokens(row_words(passage.get("row_label", ""))))  # "vocab_size 32000" also says "vocabulary size"
            if terms & subject:
                return True  # table_search chose the row because the question names its label; the table belongs to the paper, so "of Mistral 7B" need not be in the row
        names_subject = bool(terms & subject) or any(w.lower() in passage["sentence"].lower() for w in words)
        if names_subject and (terms & others or not others or (asked and _REPORTS_A_RESULT.search(passage["sentence"])) or (_SETTING.search(question) and re.search(r"\d", passage["sentence"]))):  # a value asked for is a number beside the subject ("the RMSprop optimizer with a learning rate of 1e-6")
            return True
    return False


_MODEL_FAMILY = r"(?:GPT|ChatGPT|InstructGPT|Llama|LLaMA|PaLM|Claude|Gemini|Gemma|BERT|RoBERTa|T5|FLAN|Mistral|Mixtral|Falcon|Pythia|Vicuna|Alpaca|OPT|BLOOM|Chinchilla|Gopher|Codex|Qwen|Phi|DeepSeek|Yi)"
_ENTITY = re.compile(rf"(?<![A-Za-z0-9])(?i:{_MODEL_FAMILY})(?![A-Za-z0-9])(?:[\s\-]+(?:\d+(?:\.\d+)?(?:x\d+)?[A-Za-z]?|[A-Z]{{1,3}}|XL|Base|Large|Chat|Instruct)(?![A-Za-z0-9]))*")
_VERSIONED_MODEL = re.compile(rf"(?<![A-Za-z0-9])(?i:{_MODEL_FAMILY})(?:[\s-]+(?i:\d[\w.]*|base|large|small|xl|tiny|chat|instruct|turbo))+(?![A-Za-z0-9])")


def without_versioned_models(text):
    """`text` without the models it names with a version or size ("GPT-3.5", "BERT-base", "Llama 2 70B"): such a name is that model, not the concept a registry alias of its family
    stands for ("GPT" and "BERT" are aliases of Large Language Model), so it must not make the question about that concept (27 Dec 2026)."""
    return _VERSIONED_MODEL.sub(" ", text)


_ENTITY_SKIP = re.compile(r"^(?:opt|phi|yi|t5)$", re.IGNORECASE)  # words that are also ordinary text unless they are followed by a number or a size ("opt", "phi")
_ENTITY_TOKEN = re.compile(r"[a-z0-9]+(?:\.\d+)?")


SUBJECT_SHARE = 0.3  # a model named in more than this share of a paper's sentences is what the paper is about ("Mixtral" in the Mixtral paper); a comparison model such as "Llama 2 70B" in it is not


_VALUE_WORD = re.compile(r"\b(?:sizes?|values?|numbers?|counts?|rates?|lengths?|dimensions?|parameters|layers|heads|experts|window|vocabulary|context|accuracy|scores?|percent(?:age)?)\b", re.IGNORECASE)  # what is asked of a model that makes it a request for a figure


def named_entities(question):
    """The models and systems a question names as token sequences ("Llama 2 70B" -> ["llama", "2", "70b"], "GPT-3.5" -> ["gpt", "3.5"]), found by the families papers compare ("GPT", "Llama", "Mistral", ...) followed by
    their version and size. A family word alone ("Mixtral") is an entity too; one that is also an ordinary word ("opt", "phi") counts only with a number after it."""
    found = []
    for match in _ENTITY.finditer(question or ""):
        tokens = _ENTITY_TOKEN.findall(match.group(0).lower())
        if tokens and not (len(tokens) == 1 and _ENTITY_SKIP.match(tokens[0])) and tokens not in found:
            found.append(tokens)
    return found


def _mentions(text, entity):
    """True when `text` names the entity exactly: its tokens in order, nothing between them, and no further version or size continuing it as a different model ("GPT-3.5" is not "GPT-3", "Llama 2 7B" is not "Llama 2 70B")."""
    tokens = _ENTITY_TOKEN.findall(text.lower())
    size = len(entity)
    return any(tokens[i:i + size] == entity for i in range(len(tokens) - size + 1))


def binds_entities(question):
    """True when `question` names a model or system and asks for a figure about it, so its answer must come from sentences about that model."""
    return bool(named_entities(question)) and bool(asks_for_paper_value(question) or _VALUE_WORD.search(question))


_SIZE = re.compile(r"^(?:\d+x)?\d+(?:\.\d+)?[bmk]$", re.IGNORECASE)


def _sized_subject(entity, sentences):
    """True when `entity` is the paper's subject named with its size ("Mixtral 8x7B" in the Mixtral paper) (25 Dec 2026): the family name alone is in more than SUBJECT_SHARE of the
    sentences and every size the paper prints after it is this one, so "Mixtral" in "Mixtral only uses 13B active parameters" is that model. A size the paper never prints after the
    family ("Mixtral 8x22B") or a family the paper gives in several sizes ("Llama 2 7B", "Llama 2 70B") is not."""
    words = [str(w) for w in entity] if isinstance(entity, (list, tuple)) else str(entity).split()
    if len(words) < 2 or not _SIZE.match(words[-1]):
        return False
    family = " ".join(words[:-1])
    if sum(bool(_mentions(sentence, words[:-1])) for sentence in sentences) <= SUBJECT_SHARE * len(sentences):
        return False
    sizes = {m.group(1).lower() for sentence in sentences for m in re.finditer(rf"\b{re.escape(family)}\s+(\S+?)[,.;:)]?(?=\s|$)", sentence, re.IGNORECASE) if _SIZE.match(m.group(1))}
    return sizes == {words[-1].lower()}


def bind_to_entities(paper, question, passages, frequency=None):
    """The passages that say something about the entity a value question names. For each model or system the question names (named_entities): when the paper never names it, nothing answers (None); otherwise
    only passages that name it are kept, so "How many parameters does Llama 2 70B have?" is not answered with Mixtral's 47B and a DPO learning rate is not an answer about GPT-4. An entity the paper is about
    (named in more than SUBJECT_SHARE of its sentences: "Mixtral" in the Mixtral paper) needs no mention in each quotation. Only a question that asks for a value is bound (asks_for_paper_value): returns
    `passages` unchanged otherwise."""
    if not binds_entities(question):
        return passages
    sentences = [item[4] for item in quotable_sentences(paper)]
    for entity in named_entities(question):
        mentions = sum(_mentions(sentence, entity) for sentence in sentences)
        if mentions == 0:
            return None  # the paper never names it: whatever it says about other models is not an answer
        if mentions > SUBJECT_SHARE * len(sentences) or _sized_subject(entity, sentences):
            continue
        passages = [p for p in passages if _mentions(p["sentence"], entity) or _mentions(p.get("row_label", ""), entity)]
    return passages


def verified_passages(paper, question, limit=4, why=None):
    """The passages of the hybrid search for `question` whose quotation is verified against the paper: the sentence is an exact part of the text of the page it cites (a passage without a page, from a
    session saved before pages were recorded, is kept). [] when the search finds nothing: the caller then abstains instead of guessing."""
    from backend import retrieval

    if not getattr(paper, "pages", None):  # no page text to verify a quotation against (a session saved before pages were recorded): the paragraph-level retrieval answers instead
        return []
    searched = _without_asking_verb(question) if subject_words(question) else question  # "Which languages are tested?" is about the languages, not "test" sentences (26 Dec 2026)
    query, frequency = retrieval._query(paper, searched), retrieval._index(paper)["frequency"]
    unknown = [term for term in query if not frequency.get(term)]
    if len(unknown) >= 2 and len(unknown) * 2 >= len(query):  # half or more of what the question is about never occurs in the paper ("football", "cup" and "won"): sentences that share only its other words are not an answer
        return []
    if len(unknown) >= 2 and max(frequency.get(term, 0) for term in query) <= RARE_ANCHOR:  # two of its words never occur and the rest occur in one or two sentences ("buy", "term"; "long", "stock"): a coincidence, not the subject of the paper
        return []
    words = subject_words(question)
    if words and len(absent_subject(paper, question, frequency)) == len(words):  # nothing the question asks about ("Which experts ...?" of a paper without experts) occurs: no passage answers it (17 Dec 2026); one unknown word of several may be the reader's paraphrase ("text-condensing task")
        if why is not None:
            why.append("subject")
        return []
    if len(query) == 2 and unknown and max(frequency.get(term, 0) for term in query) <= 2:  # the other word of a two-word question ("capital of France") occurs in one or two sentences of the whole paper: a coincidence, not an answer
        return []
    pages = {page.page_number: _norm(page.text) for page in getattr(paper, "pages", []) or []}
    checked: list[Any] = []
    for depth in (limit, limit * 2):  # a deeper search only when front-matter lines were left out, so an ordinary answer is ranked exactly as before
        found, checked, skipped = hybrid_search(paper, searched, depth), [], False
        for passage in found:
            number = passage.get("page_number")
            if front_matter(paper, passage):
                skipped = True
            elif number is not None and number in pages and _norm(passage["sentence"]) in pages[number]:
                checked.append(passage)
        if not skipped or len(checked) >= limit:
            break
    bound = bind_to_entities(paper, question, checked)
    if bound is None or (not bound and binds_entities(question)):  # the question names a model the paper does not name, or no retrieved passage speaks about it: abstain rather than quote another model's figure
        if why is not None:
            why.extend(["subject", "entity"])
        return []
    checked = bound
    setting = asked_setting(question)
    if checked and setting:  # "What is the batch size?": a sentence that states some other setting's value ("a context size of 32k") is not the answer (24 Dec 2026)
        from backend.retrieval import states_a_value

        checked = [passage for passage in checked if names_setting(passage["sentence"], setting) and states_a_value(passage["sentence"])]
        if not checked:
            if why is not None:
                why.append("subject")
            return []
    if checked and not _speaks_to(checked, question, frequency):
        if why is not None:
            why.append("subject")  # `why` tells the caller the paper does not speak to the question's subject, so no fallback search should quote it either
        return []
    return checked[:limit]
