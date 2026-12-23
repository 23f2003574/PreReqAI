"""Hybrid evidence retrieval for questions that name no concept: the lexical search PreReqAI already had, then BM25 with section-role weighting as a conservative fallback.

Both work on the same stored, quotable sentences (backend/evidence.quotable_sentences), so every passage either returns is an exact quotation of the page it cites and a model's
citations of it are checked exactly as before (backend/tutor/grounding.verify). `hybrid_search` returns the lexical passages unchanged and, only when they are fewer than
`MIN_LEXICAL`, adds BM25 passages (best first) that pass a conservative gate: they must match at least MIN_TERMS distinct query terms (one when the query has just one) and reach MIN_RELATIVE of
the best score. A question with no usable terms, or a paper with no quotable sentence, retrieves nothing. BM25 uses k1=1.5, b=0.75 over stemmed content terms; sentences in instructional sections
(Background, Method...) are weighted ROLE_WEIGHT["instructional"], related-work sentences less; the weights break ties and nudge, they never admit a sentence with no matching term."""
from typing import Any
import math
import re
import weakref

from backend.evidence import KEY_VALUE_HEADERS, figure_text, passage_id, quotable_sentences
from backend.prerequisites.missing_prerequisite_analyzer import section_role

K1, B = 1.5, 0.75
ROLE_WEIGHT = {"instructional": 1.15, "other": 1.0, "related": 0.9}
MIN_TERMS, MIN_RELATIVE, MIN_LEXICAL = 2, 0.4, 2
RARE_SHARE, RARE_MIN_CHARS = 0.10, 4
RRF_K, POOL, BM25_WEIGHT = 60, 3, 1.5  # reciprocal-rank fusion constant, and how many times `limit` passages each search contributes to the fusion  # a single matching term is enough when it occurs in at most this share of the paper's sentences (and has at least RARE_MIN_CHARS letters)


_COMPOUND = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)+")
_MIXED = re.compile(r"(?<![a-z0-9])(?=[a-z]*\d)(?=\d*[a-z])[a-z0-9]{2,}(?![a-z0-9])")


_GREEK_NAMES = {"α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "ε": "epsilon", "ϵ": "epsilon", "θ": "theta", "λ": "lambda", "μ": "mu", "σ": "sigma", "τ": "tau", "ϕ": "phi", "φ": "phi", "ω": "omega"}
_GREEK = re.compile("|".join(_GREEK_NAMES))


def _tokens(text):
    """The stemmed content terms of a text for BM25. Beyond the shared `_terms`: the parts of a hyphenated compound are terms too ("grade-school" also gives "grade" and "school", so a question that
    writes the words apart still matches the paper's compound and the reverse), and a token that mixes letters and digits ("13b", "t5", "k2") is a term, which `_terms` drops with every number."""
    from backend.session.context_retriever import _GENERIC, _stem, _terms

    text = _GREEK.sub(lambda m: f" {_GREEK_NAMES[m.group(0)]} ", text)  # "β = 0.1" and a question's "beta" are one term
    lower = text.lower()
    terms = _terms(text)
    for compound in _COMPOUND.findall(lower):
        terms.extend(_stem(part) for part in compound.split("-") if len(part) > 2 and part not in _GENERIC and not part.isdigit())
    terms.extend(_MIXED.findall(lower))
    return terms


def _query(paper, question):
    from backend.concepts.concept_registry import ConceptRegistry
    from backend.session.context_retriever import _stem
    from backend.tutor.grounding import _acronyms, _pattern

    from backend.tutor.grounding import pervasive

    registry = {c.name: c for c in ConceptRegistry(custom=True).all()}
    query = set(_tokens(question)) | {_stem(term) for term in _acronyms(question)}
    sentences = None
    for name, concept in registry.items():
        if _pattern(concept).search(question):
            sentences = sentences if sentences is not None else [c[4] for c in quotable_sentences(paper)]
            if not pervasive(concept, sentences):  # the paper's own subject (DPO in the DPO paper) is not what a question naming it asks about
                query |= set(_tokens(name))
    return query


_INDEXES: dict = {}  # id(paper) -> (weak reference to the paper, index); a paper is not hashable, so it is keyed by identity and the entry goes when the paper does


def _index(paper):
    """What BM25 needs from a paper and a question never changes: the quotable sentences, their stemmed terms, the set of terms of each, the average length and how many sentences contain each term. It is built
    once per paper (kept while the paper object lives and its paragraphs and pages are the same) instead of for every question; the result of a search is identical to rebuilding it each time."""
    marker = (id(getattr(paper, "paragraphs", None)), len(getattr(paper, "paragraphs", None) or []), id(getattr(paper, "pages", None)), len(getattr(paper, "pages", None) or []))
    held = _INDEXES.get(id(paper))
    cached = held[1] if held is not None and held[0]() is paper else None
    if cached is not None and cached["marker"] == marker:
        return cached
    candidates = quotable_sentences(paper)  # every sentence is indexed, so the term statistics stay the paper's own; captions and figure labels are only never returned (see "prose")
    docs = [_tokens(sentence) for _, _, _, _, sentence, _ in candidates]
    sets = [set(doc) for doc in docs]
    frequency: dict[str, Any] = {}
    for terms in sets:
        for term in terms:
            frequency[term] = frequency.get(term, 0) + 1
    from backend.evidence import row_words, table_row_passages

    for row in table_row_passages(paper):  # the words of a parameter table's labels ("vocab_size") count as words the paper has, so a question about them is not taken for a question about something it never mentions
        if row.get("kind") == "table_row" and len(row.get("cells", [])) == 2:
            for term in set(_tokens(row_words(row["row_label"]))):
                frequency.setdefault(term, 1)
    built = {"marker": marker, "local": _local_terms([c[4] for c in candidates]), "symbols": _symbol_terms([c[4] for c in candidates], frequency), "candidates": candidates, "prose": _prose_positions(candidates), "docs": docs, "sets": sets, "frequency": frequency, "average": (sum(len(d) for d in docs) / len(docs)) if docs else 1.0}
    built["average"] = built["average"] or 1.0
    try:
        _INDEXES[id(paper)] = (weakref.ref(paper), built)
        weakref.finalize(paper, _INDEXES.pop, id(paper), None)
    except TypeError:  # an object that cannot be weakly referenced is simply indexed every time
        _INDEXES.pop(id(paper), None)
    return built


def _local_terms(sentences):
    """{abbreviation key (lower case): [stemmed terms of the phrase]} for the paper's own definitions of its abbreviations (backend/abbreviations.py: "Full Phrase (ABBR)", "ABBR (Full Phrase)", "also known as", plurals, mixed case), kept only when the
    abbreviation's capitals are the initials of the phrase. They are read from this paper's sentences only and kept with its index, so no definition reaches another paper."""
    from backend.abbreviations import find_definitions

    return {key: _tokens(item["phrase"]) for key, item in find_definitions(sentences).items()}


SYMBOL_VALUE_BOOST = 3.0  # a sentence that gives a value to the symbol a question names or the paper's prose ties to it ("β = 0.1") outranks sentences that only share its words
SYMBOL_SHARE = 0.1  # a word in more than this share of a paper's sentences ("model", "policy", "DPO") says nothing about which symbol is meant


def _symbol_terms(sentences, frequency):
    """{symbol name ("beta"): stemmed terms} that the paper's own glossary and explanatory prose attach to each Greek-letter symbol (equation_links.symbol_glossary), without the words that are everywhere in the paper and without
    the symbol's own name. "where β is a parameter controlling the deviation from the base reference policy" and "scaled by β ... the strength of the KL constraint" make "kl" and "constraint" terms of beta; a word the paper never
    puts beside the symbol is not."""
    from backend.parsing.equation_links import symbol_glossary

    limit = SYMBOL_SHARE * max(1, len(sentences))
    found = {}
    for symbol, texts in symbol_glossary(sentences).items():
        name = _GREEK_NAMES.get(symbol.lower())
        if name:
            terms = {t for text in texts for t in {*_tokens(text), *(_stem_word(a.lower()) for a in re.findall(r"\b[A-Z]{2,5}\b", text))} if frequency.get(t, 0) <= limit and len(t) >= 2}
            found[name] = terms - set(_tokens(name))
    return found


def _symbol_expansion(question, query, symbols):
    """{symbol name: ALIAS_WEIGHT} for each symbol whose glossary terms (_symbol_terms) the question uses: "What is the KL coefficient used by DPO?" says "kl", which the paper's own prose ties to β, so "beta" joins the query and a
    sentence that gives β a value ("β = 0.1") is counted as the value asked for. A symbol the question already names is left alone."""
    return {name: ALIAS_WEIGHT for name, terms in symbols.items() if query & terms and name not in query and _stem_word(name) not in query}


def _local_expansion(question, query, local):
    """The terms of the paper's own definition that the question's abbreviation stands for, and the abbreviation when the question gives the phrase: {term: ALIAS_WEIGHT}, at most what the question does not already say."""
    found, words = {}, set(re.findall(r"[A-Za-z]+", question.lower()))
    stems = set(_tokens(question))
    for letters, phrase in local.items():
        if letters in words or letters + "s" in words:
            found.update({t: ALIAS_WEIGHT for t in phrase if t not in query})
        elif phrase and all(t in stems for t in phrase):
            found.update({t: ALIAS_WEIGHT for t in _tokens(letters) if t not in query})
    return found


ALIAS_WEIGHT, FEEDBACK_WEIGHT, FEEDBACK_DOCS, FEEDBACK_TERMS = 0.5, 0.3, 3, 4  # an alias of a concept the question names counts half a query term; a term the best passages share, 0.3 (at most FEEDBACK_TERMS of them, from the top FEEDBACK_DOCS passages)
PHRASE_WEIGHT = 2.0  # the weight, in terms, of a phrase of two question terms found next to each other
NUMERIC_BOOST = 1.15  # a question asking "how many/much/often" or for a size, rate or share prefers a sentence that holds a number
_NUMERIC_QUESTION = re.compile(r"\b(?:how (?:many|much|often|long|far|large|big)|(?:what|which) (?:\w+ )?(?:percentage|share|fraction|size|number|rate|value)|values? of|(?:what|which) (?:is|are) (?:the|our|their) [\w\- ]{1,40}? (?:used|chosen|set|employed|adopted|reported|size|length|dimension|count|number|rate))\b", re.IGNORECASE)  # "what learning rate", "what value of beta", "what is the optimizer used in DPO"
_DIGIT = re.compile(r"\d")
_LABEL = re.compile(r"\b(?:figure|fig\.|table|section|appendix|equation|eq\.|algorithm|theorem)\s*[a-z]?\d+(?:\.\d+)*|\[\d[\d,\s\-]*\]", re.IGNORECASE)
_NUMBER_WORD = re.compile(r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|hundred|thousand|million|billion|half|double|twice)\b", re.IGNORECASE)
_QUANTITY_QUESTION = re.compile(r"\bhow (?:many|much)\b|\b(?:percentage|share|fraction|size|number|count|length|dimension|rate|values?)\b", re.IGNORECASE)  # asks for an amount (not "how far" or "how long" in the sense of a duration of text)
NO_VALUE_PENALTY = 0.6  # a "how many / what value" question is answered by a sentence that states a value: one with no number (a figure caption, a definition) ranks lower


def states_a_value(sentence):
    """Whether `sentence` holds a number or a number word, not counting "Figure 1", "Table 2" and "[11]" labels."""
    bare = _LABEL.sub(" ", sentence)
    return bool(_DIGIT.search(bare) or _NUMBER_WORD.search(bare))
COUNT_BOOST = 3.0  # a "how many X" question is answered by a sentence that writes a number right before X ("8 groups")
_COUNTED = re.compile(r"(?<![\w.])\d[\d,.]*\s+([a-z][a-z\-]+)", re.IGNORECASE)
_COUNTED_UNIT = re.compile(r"(?<![\w.])\d[\d,.]*(?:[kmbt]|[kmbt]b)?\s+([a-z][a-z\-]+)", re.IGNORECASE)  # "8 groups", "47B parameters", "32k tokens": a number with a unit suffix, counted for amount questions
_VALUED = re.compile(r"([A-Za-z]{3,}|[\u03b1-\u03c9\u03d5\u03f5])\s*(?:=|of|is|was|to)\s*[-+]?\d", re.IGNORECASE)  # "β = 0.1", "batch size of 64", "learning rate of 1e-6": a value given to the very thing asked


def _stem_word(word):
    from backend.session.context_retriever import _stem

    return _stem(word.lower())


SYNONYMS = (  # groups of words a paper and a reader use for the same thing; a question word brings the others in at ALIAS_WEIGHT (stemmed, so every inflection is covered)
    ("example", "exemplar", "demonstration", "instance"), ("appear", "emerge", "arise", "occur"), ("grow", "scale", "larger", "increase", "bigger"), ("math", "maths", "mathematics", "arithmetic"),
    ("beat", "outperform", "surpass", "exceed"), ("fast", "speed", "latency", "throughput"), ("cost", "overhead", "expensive", "price"), ("improve", "gain", "boost", "enhance"),
    ("method", "approach", "technique", "procedure"), ("use", "employ", "utilize", "apply"), ("show", "demonstrate", "reveal", "indicate"), ("small", "fewer", "reduced", "lightweight"),
    ("refuse", "decline", "reject", "abstain"), ("harmful", "toxic", "unsafe", "offensive"), ("help", "assist", "support"), ("train", "pretrain", "fine-tune", "finetune"),
    ("dataset", "corpus", "benchmark"), ("measure", "metric", "evaluate", "score"), ("limit", "restrict", "bound", "cap"), ("reason", "reasoning", "inference", "deduce"),
    ("step", "stage", "phase"), ("choose", "select", "pick", "prefer"), ("avoid", "prevent", "alleviate", "mitigate"), ("memory", "cache", "storage"),
)
DEFINITION_BOOST = 1.2  # "What is X?" prefers a sentence that defines something
_DEFINITIONAL_QUESTION = re.compile(r"^\s*(?:what\s+(?:is|are|does)\b|define\b|how\s+is\b.{0,40}\bdefined)", re.IGNORECASE)
_DEFINITION = re.compile(r"\b(?:is|are|refers? to|defined as|we define|called|termed|consists? of|a series of|a sequence of|denotes?)\b", re.IGNORECASE)


def _synonym_terms(query):
    """{term: ALIAS_WEIGHT} for the other words of each SYNONYMS group that one of the question's terms belongs to."""
    from backend.session.context_retriever import _stem

    groups = [{_stem(word) for word in group} for group in SYNONYMS]
    return {other: ALIAS_WEIGHT for group in groups if group & query for other in group - query}


def _alias_terms(question, query):
    """The stemmed terms of the other names of every concept the question names ("DPO" brings "direct preference optimization", and the reverse) that the question does not already use: {term: ALIAS_WEIGHT}."""
    from backend.concepts.concept_registry import ConceptRegistry
    from backend.tutor.grounding import _pattern

    found = {}
    for concept in ConceptRegistry(custom=True).all():
        if _pattern(concept).search(question):
            for name in (concept.name, *concept.aliases):
                for term in _tokens(name):
                    if term not in query:
                        found[term] = ALIAS_WEIGHT
    return {**_synonym_terms(query), **found}


def _feedback_terms(index, ranked, query, weights):
    """Pseudo-relevance feedback, bounded: the terms (not already in the query) that occur in at least two of the best FEEDBACK_DOCS passages and are rare in the paper, most distinctive first, at most FEEDBACK_TERMS: {term: FEEDBACK_WEIGHT}.
    They only re-weigh passages that already match an original query term; they never admit one."""
    total = len(index["docs"])
    counts: dict[str, Any] = {}
    for position in ranked[:FEEDBACK_DOCS]:
        for term in index["sets"][position]:
            if term not in query and term not in weights and len(term) >= RARE_MIN_CHARS:
                counts[term] = counts.get(term, 0) + 1
    shared = [t for t, c in counts.items() if c >= 2 and index["frequency"].get(t, 0) <= RARE_SHARE * total]
    shared.sort(key=lambda t: (index["frequency"].get(t, 0), t))
    return {term: FEEDBACK_WEIGHT for term in shared[:FEEDBACK_TERMS]}


def bm25_search(paper, question, limit=5, expand=True):
    """Passages ranked by BM25 with role weighting (the same dictionaries as evidence.build_evidence), best first; [] when nothing passes the gate. With `expand` (the default) the query also carries the other names of the concepts it names
    and, from a first pass, a few terms the best passages share (see _alias_terms, _feedback_terms), at a fraction of an original term's weight; the term gate counts original terms only, so expansion re-ranks and never admits a sentence."""
    from backend.tutor.grounding import named_concepts

    query = _query(paper, question)
    index = _index(paper)
    candidates = index["candidates"]
    if not query or not candidates:
        return []
    docs, sets, frequency, total, average = index["docs"], index["sets"], index["frequency"], len(index["docs"]), index["average"]
    weights = {**_local_expansion(question, query, index.get("local", {})), **_alias_terms(question, query), **_symbol_expansion(question, query, index.get("symbols", {}))} if expand else {}
    from backend.session.context_retriever import _terms

    ordered = _terms(question)  # the question's terms in the order it says them: two that follow each other are a phrase
    pairs = {(a, b) for a, b in zip(ordered, ordered[1:]) if a != b} if expand else set()
    numeric = bool(_NUMERIC_QUESTION.search(question))
    quantity = numeric and bool(_QUANTITY_QUESTION.search(question))
    definitional = bool(_DEFINITIONAL_QUESTION.search(question))

    linked = {name for name in index.get("symbols", {}) if name in weights or name in query or _stem_word(name) in query} if expand and numeric else set()

    def rank(extra):
        scored = []
        for position, (doc, terms, candidate) in enumerate(zip(docs, sets, candidates)):
            shown = index["prose"][position]  # prose only: a caption title stands for the caption sentence after it; a figure's own labels are no passage
            if shown is None:
                continue
            _, _, _, section, sentence, number = candidates[shown]
            matched = [term for term in query if term in terms]
            counted = expand and numeric and (any(_stem_word(word) in query for word in (_COUNTED_UNIT if quantity else _COUNTED).findall(sentence))
                                               or any(_stem_word(_GREEK_NAMES.get(word, word)) in query or _stem_word(_GREEK_NAMES.get(word, word)) in weights for word in _VALUED.findall(sentence)))  # a value given to a word the question uses or a synonym of it ("KL coefficient" and "β = 0.1")
            if not matched and not counted:
                continue
            if matched and (len(matched) < MIN_TERMS and len(query) >= MIN_TERMS and not counted and not (len(matched[0]) >= RARE_MIN_CHARS and frequency.get(matched[0], 0) <= RARE_SHARE * total)):
                continue
            score = 0.0
            for term, weight in [*((t, 1.0) for t in matched), *((t, w) for t, w in extra.items() if t in terms)]:
                df = frequency[term]
                idf = math.log(1 + (total - df + 0.5) / (df + 0.5))
                count = doc.count(term)
                score += weight * idf * count * (K1 + 1) / (count + K1 * (1 - B + B * len(doc) / average))
            if pairs:  # a phrase of the question that the sentence says too (the same two terms next to each other) is worth more than the two terms apart
                adjacent = {(a, b) for a, b in zip(doc, doc[1:])}
                for a, b in pairs & adjacent:
                    score += PHRASE_WEIGHT * (math.log(1 + (total - frequency.get(a, 0) + 0.5) / (frequency.get(a, 0) + 0.5)) + math.log(1 + (total - frequency.get(b, 0) + 0.5) / (frequency.get(b, 0) + 0.5))) / 2
            boost = (((NUMERIC_BOOST if states_a_value(sentence) else NO_VALUE_PENALTY) if quantity else NUMERIC_BOOST if _DIGIT.search(sentence) else 1.0) if expand and numeric else 1.0) * (DEFINITION_BOOST if expand and definitional and _DEFINITION.search(sentence) else 1.0)
            if counted:
                boost *= COUNT_BOOST  # "We selected 8 groups": a number stated next to the very thing the question counts
                if linked & {_GREEK_NAMES.get(word, word).lower() for word in _VALUED.findall(sentence)}:
                    boost *= SYMBOL_VALUE_BOOST  # "β = 0.1" for a question about beta, or about what the paper's own prose ties to beta (the KL coefficient): the value is the answer
            scored.append((-(score * ROLE_WEIGHT[section_role(section)] * boost), position, section, sentence, number))
        scored.sort(key=lambda item: item[:2])
        return scored

    scored = rank(weights)
    if expand and scored:
        extra = {**weights, **_feedback_terms(index, [item[1] for item in scored], query, weights)}
        scored = rank(extra)
    if not scored:
        return []
    scored.sort(key=lambda item: item[:2])
    best = -scored[0][0]
    names = [c.name for c in getattr(paper, "concepts", []) or []]
    unique = list({passage_id(item[2], item[3]): item for item in reversed(scored)}.values())[::-1]  # a caption title and the sentence it stands for: the better score once
    unique.sort(key=lambda item: item[:2])
    return [{"passage_id": passage_id(section, sentence), "sentence": sentence, "page_number": number, "section": section, "concepts": named_concepts(names, sentence)}
            for score, _, section, sentence, number in unique[:limit] if -score >= MIN_RELATIVE * best]


def _prose_positions(candidates):
    """For each indexed sentence, the position of the sentence returned in its place: itself for prose; for a caption title ("Figure 1: Mixture of Experts Layer.") the prose sentence after it in the same
    paragraph, which is what the caption says; None for a figure's own labels or a caption with nothing after it (24 Dec 2026)."""
    shown: list[int | None] = []
    for position, candidate in enumerate(candidates):
        if not figure_text(candidate[4]):
            shown.append(position)
            continue
        after = candidates[position + 1] if position + 1 < len(candidates) else None
        shown.append(position + 1 if after is not None and after[:2] == candidate[:2] and not figure_text(after[4]) else None)
    return shown


CONTEXT_TOP = 2  # the best passages whose next sentence is offered as context


def _with_context(paper, found, limit):
    """`found` followed, while there is room under `limit`, by the sentence after each of the first CONTEXT_TOP passages (then the one before): a question's answer often sits in the sentence next to the one that
    shares its words. They come after every ranked passage, never displace one, and are exact stored sentences with their own page, so quotations stay verbatim."""
    from backend.tutor.grounding import named_concepts

    candidates = [c for c in quotable_sentences(paper) if not figure_text(c[4])]
    position = {passage_id(c[3], c[4]): i for i, c in enumerate(candidates)}  # prose neighbours only
    names = [c.name for c in getattr(paper, "concepts", []) or []]
    result, seen = list(found), {p["passage_id"] for p in found}
    for passage in found[:CONTEXT_TOP]:
        at = position.get(passage["passage_id"])
        for neighbour in () if at is None else (at + 1, at - 1):
            if 0 <= neighbour < len(candidates) and len(result) < limit:
                _, _, _, section, sentence, number = candidates[neighbour]
                identifier = passage_id(section, sentence)
                if identifier not in seen:
                    seen.add(identifier)
                    result.append({"passage_id": identifier, "sentence": sentence, "page_number": number, "section": section, "concepts": named_concepts(names, sentence), "context": True})
    return result


TABLE_WEIGHT = 3.0  # the table list is gated strictly (below), so a row that passes outranks a paragraph hit of the other two lists
TABLE_MIN_TERMS, TABLE_MIN_COVERAGE = 2, 0.5  # a table row is offered only when question terms occur in BOTH its row label and its column headers (the caption alone never admits a row), at least this many distinct ones and this share of all of them


_QUANTITY_CUE = re.compile(r"\b(?:scores?|accuracy|percent(?:age)?|values?|time|rates?|numbers?|results?|how (?:much|many)|perplexity|latency|f1|bleu|rouge|mean|average)\b", re.IGNORECASE)  # a question that asks for a figure
_SETTING_CUE = re.compile(r"\b(?:size|length|dimension|count|how (?:large|big|wide|deep|long|tall))\b", re.IGNORECASE)  # a settings-table row ("window_size 4096") is asked for by what it measures; the other table rows still need a quantity cue


_MEASURE_WORDS = re.compile(r"\bhow (?:large|big|wide|deep|long|tall)\b|\bhow many\b.*\b(?:dimensions?|dims?)\b", re.IGNORECASE)  # "how large is the vocabulary" asks for its size, "how long is the context" for its length
_ABBREVIATED = {"kv": "key value", "attn": "attention", "ctx": "context", "emb": "embedding", "vocab": "vocabulary", "dim": "dimension", "dims": "dimension", "lr": "learning rate", "bs": "batch size"}
_FRAME_TERMS = frozenset(_tokens("many much have has had use uses used using does do did large big wide deep long tall number count"))


def _wording_terms(question):
    """The terms a question's wording adds for a settings row ("n_layers" is "number layers", "vocab_size" is "vocabulary size"): "how large / big / wide / long" asks for a size, a length or a dimension, "how many" for a
    number, and an abbreviation a paper's labels also use (kv, attn, ctx, vocab) is spelled out. They only complete a row label the question already names in part; they never admit a row on their own."""
    lowered = question.lower()
    extra = list(_tokens("number")) if re.search(r"\bhow many\b|\bnumber of\b|\bcount\b", lowered) else []
    if _MEASURE_WORDS.search(question):
        extra += _tokens("size length dimension")
    for short, full in _ABBREVIATED.items():
        if re.search(rf"(?<![a-z0-9]){short}(?![a-z0-9])", lowered):
            extra += _tokens(full)
    return set(extra)


def _named_terms(question):
    """Terms of the question that name an entity (a capitalised word after the first, or one with a digit: "Mistral 7B", "GPT-4"): they say whose value is asked, not which value, so they do not count against the share of the question a row label covers."""
    return {t for word in re.findall(r"[A-Za-z0-9][A-Za-z0-9\-]*", question)[1:] if word[0].isupper() or any(c.isdigit() for c in word) for t in _tokens(word)}


def _is_key_value_row(row):
    return len(row.get("cells", [])) == 2 and (row.get("headers") or [""])[0].lower() in KEY_VALUE_HEADERS


def table_search(paper, question, limit=4):
    """Table-row passages (backend/evidence.table_row_passages) that the question addresses by row and column: some of its terms are in the row label, some in the column headers, together at least TABLE_MIN_TERMS
    distinct terms and TABLE_MIN_COVERAGE of the query. Only for a question that asks for a figure (_QUANTITY_CUE). Best first (share of the query's terms covered), ties in paper order; only rows whose every cell verifies against its page are offered. Empty otherwise."""
    from backend.evidence import label_terms, table_row_passages, verify_table_row

    query = set(_tokens(question))
    asks_figure = bool(_QUANTITY_CUE.search(question))
    if len(query | _wording_terms(question)) < TABLE_MIN_TERMS or not getattr(paper, "tables", None) or not (asks_figure or _SETTING_CUE.search(question)):  # a question that asks for no figure is answered by prose, which a table row must not displace
        return []
    scored = []
    wording = _wording_terms(question)
    covered = (query - _named_terms(question) - _FRAME_TERMS) or query  # the question's own content terms: what a settings label has to cover
    for order, row in enumerate(table_row_passages(paper)):
        if _is_key_value_row(row):  # "window_size 4096": the whole label is named by the question (abbreviations spelled out), the generic headers "Parameter" / "Value" need not be
            label = set(_tokens(label_terms(row["row_label"])))
            asked = query | wording
            matched = asked & label
            core = label - {"number"}  # "n_layers" is "number layers": a question that says "layers" names it
            if core and core <= asked and len(matched & core) >= min(TABLE_MIN_TERMS, len(core)) and len(matched & query) / len(covered) >= TABLE_MIN_COVERAGE and verify_table_row(paper, row):
                scored.append((-len(matched) / len(covered) - 0.01, order, row))
            continue
        if not asks_figure:
            continue  # only a settings row ('window_size 4096') answers a question that asks for a size, a length or a count and for no other figure
        in_label, in_headers = query & set(_tokens(row["row_label"])), query & set(_tokens(" ".join(row["headers"])))
        matched = in_label | in_headers
        if in_label and in_headers and len(matched) >= TABLE_MIN_TERMS and len(matched) / len(query) >= TABLE_MIN_COVERAGE and verify_table_row(paper, row):
            scored.append((-len(matched) / len(query), order, row))
    scored.sort(key=lambda item: item[:2])
    return [row for _, _, row in scored[:limit]]


def _keep_leaders(order, leaders, limit):
    """The fused order with each search's own first passage inside the first `limit`: a sentence one search ranks first is never lost by the fusion because the other search does not list it
    (reciprocal rank alone puts a passage two lists hold at middling ranks above it). A leader that is not already there takes the place of the lowest fused passage; the rest keep their order."""
    top = list(order[:limit])
    for leader in leaders:
        if leader in top:
            continue
        if len(top) < limit:
            top.append(leader)
            continue
        slot = next((i for i in range(len(top) - 1, -1, -1) if top[i] not in leaders), None)
        if slot is not None:
            top[slot] = leader
    return top + [identifier for identifier in order if identifier not in top]


def hybrid_search(paper, question, limit=4):
    """Lexical and BM25 passages fused by reciprocal rank (score 1 / (RRF_K + rank) summed over the lists a passage is in; the lexical list is the paper's own evidence search, BM25 the weighted statistical one), best
    first, none repeated, then the neighbouring sentence of the best ones as context while room is left; at most `limit`. Both searches always run: a passage that both find rises above one only a single search finds, and a
    question the lexical search answers badly (a single decisive rare term such as "beta") is no longer left to it. Every passage is still an exact quotation of the page it cites."""
    from backend.tutor.grounding import search_evidence

    lexical = list(search_evidence(paper, question, limit * POOL))
    statistical = bm25_search(paper, question, limit * POOL)
    scores: dict[str, Any] = {}
    passages: dict[str, Any] = {}
    for weight, ranking in ((1.0, lexical), (BM25_WEIGHT, statistical), (TABLE_WEIGHT, table_search(paper, question, limit * POOL))):
        for rank, passage in enumerate(ranking, start=1):
            identifier = passage["passage_id"]
            scores[identifier] = scores.get(identifier, 0.0) + weight / (RRF_K + rank)
            passages.setdefault(identifier, passage)
    order = sorted(scores, key=lambda identifier: -scores[identifier])  # stable: ties keep the lexical-first insertion order
    order = _keep_leaders(order, [ranking[0]["passage_id"] for ranking in (lexical, statistical) if ranking], limit)
    found = [passages[identifier] for identifier in order[:limit]]
    return _with_context(paper, found, limit) if found else found
