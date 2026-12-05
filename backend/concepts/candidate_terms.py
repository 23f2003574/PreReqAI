"""Candidate concepts a paper uses that PreReqAI's registry does not know, for the learner to confirm (never added by themselves).

Two kinds of evidence, in the paper's own words: a DEFINITION (the paper abbreviates a phrase "natural selection (NS)", "we call X", "X is defined as", "so-called X", "also known as X",
"referred to as X") and REPETITION (a two- or three-word phrase that occurs at least MIN_MENTIONS times across at least MIN_PARAGRAPHS paragraphs and does not start or end with a function
word). Each candidate carries the sentence that shows it, its page and section, how often it is mentioned, and why it was proposed; candidates are ranked by definition first, then
spread and frequency, and phrases the registry already knows (by name or alias) are dropped. Nothing here enters the prerequisite graph: a confirmed concept is detected like any other but has no
prerequisite rules, which PreReqAI reports as unsupported rather than as needing nothing."""
from typing import Any
import re

MIN_MENTIONS, MIN_PARAGRAPHS, MAX_CANDIDATES = 3, 2, 20
_STOP = frozenset("""a an the of and or in on at to for with by from as is are was were be been being this that these those it its we our us they their there here which who whom whose what when where while
how why not no nor but if then than so such can could may might must shall should will would do does did done have has had having also both each other some any all more most many much one two three first second
new use used using based given let thus hence per via over under between among into within without across about after before during further however therefore moreover although because since only very""".split())
_CONJUNCTIONS = frozenset("and or but vs versus nor than".split())
# A phrase with a finite verb is a clause fragment ("outperforms llama", "gqa achieves"), never a term; academic filler is no term either ("prior work", "inter alia").
_VERBS = frozenset("""outperforms outperform achieves achieve improves improve shows show shown propose proposes proposed demonstrate demonstrates enables enable uses yields obtains obtain exhibits requires require reduces
reduce provides provide allows allow leads lead makes make gives give consists contains includes matches match beats beat surpasses surpass advise advises rewrite rewrites think thinks outperformed achieved
improved started flipped loaded""".split())
_FILLER = frozenset({"prior work", "related work", "future work", "previous work", "recent work", "inter alia", "et al", "state of the art", "this paper", "these results", "our results", "our method", "our approach", "our model", "united states",
                     "ground truth", "natural language", "existing methods", "superior performance", "higher quality", "faster inference", "less bias", "last layers", "every token", "same expert", "google research", "human study",
                     "multiple choice", "intermediate steps", "final answer", "appendix table", "answer choices"})
_FILLER_WORDS = frozenset("our their this these those such same other previous prior recent superior better worse higher lower best last every less faster slower".split())
# Words no technical term of two or three words contains: a participle or adverb of running prose ("selected experts", "coin still heads", "following sentence plausible"), a deictic or quantity word ("above choices", "full").
_GENERIC_WORDS = frozenset("""following using called given based selected preferred corresponding above below various several different full whole entire still just only also even already often usually mostly mainly
simply typically roughly nearly almost hence thus respectively larger smaller bigger greater lesser close specific original you your yours them""".split())
_GENERIC_HEADS = frozenset("models response responses datasets labels scores outputs examples tasks results methods".split())  # "xxl models", "rlhf response", "summarization datasets": a plural generic head with a modifier is a description of things, not a term (a singular "reward model" is)
_WORD = r"[A-Za-z][A-Za-z\-]{2,}"
from backend.sentences import split_sentences
_ABBREVIATED = re.compile(rf"\b((?:{_WORD})(?: {_WORD}){{1,3}}) \(([A-Z][A-Za-z]{{1,7}}s?)\)")
_NAMED = re.compile(rf"(?:\bso-called |\balso known as |\bknown as |\breferred to as |\b(?:is|are) called )[\"\u201c]?({_WORD}(?: {_WORD}){{0,2}})", re.IGNORECASE)
_WE_CALL = re.compile(rf"\bwe (?:call|term|define|denote)\b[^.]{{0,25}}?\b(?:as )?(?:the )?[\"\u201c]?({_WORD}(?: {_WORD}){{1,2}})", re.IGNORECASE)  # at least two words: "we call the spread" is not a term
_DEFINED = re.compile(rf"\b({_WORD}(?: {_WORD}){{0,2}}) (?:is|are) defined as\b", re.IGNORECASE)
_BACK = re.compile(r"^\s*(?:\d+\.?\s*)?(?:references|bibliography|acknowledg|appendix)", re.IGNORECASE)


# Words that end in "s" without being plurals, or whose plural is irregular. A suffix is never stripped from a word in KEEP, and IRREGULAR gives the singular directly, so "news", "physics" and "bias" stay as they are
# and "analyses" meets "analysis". Anything not listed follows the conservative rules in `_singular`.
KEEP = frozenset("""news physics bias analysis basis hypothesis thesis axis lens atlas gas chaos corpus bayes gauss lagrange markov status series species mathematics statistics economics robotics dynamics kinetics optics
                    genetics logistics analytics metrics bus focus virus campus census consensus apparatus calculus radius nucleus syllabus abacus access success process class pass loss cross mass boss glass across less unless
                    plus thus perhaps always sometimes towards its this has was does yes as us is""".split())
IRREGULAR = {"analyses": "analysis", "bases": "basis", "hypotheses": "hypothesis", "theses": "thesis", "axes": "axis", "matrices": "matrix", "indices": "index", "vertices": "vertex", "criteria": "criterion",
             "phenomena": "phenomenon", "data": "datum", "schemata": "schema", "corpora": "corpus", "lemmata": "lemma", "children": "child", "men": "man", "people": "person"}


def _singular(word):
    """The singular of one lower-case word, by conservative rules: words in KEEP and words ending "ss", "us", "is" or "ics" are left alone, irregular plurals are listed, "ies" becomes "y" and "-ches/-shes/-xes/-zes/-sses" lose
    "es"; any other final "s" is dropped only from a word of five or more letters. A plural that no rule recognises stays a plural: a missed variant is a smaller harm than merging two different words."""
    if word in KEEP:
        return word
    if word in IRREGULAR:
        return IRREGULAR[word]
    if len(word) <= 4 or word.endswith(("ss", "us", "is", "ics")) or not word.endswith("s"):
        return word
    if word.endswith("ies") and len(word) > 5:
        return word[:-3] + "y"
    if word.endswith(("ches", "shes", "xes", "zes", "sses")):
        return word[:-2]
    return word[:-1]


def _norm(term):
    """A term with case, hyphens, possessives and number agreement ignored, so "language models" meets "language model", "Chain-of-Thought" meets "chain of thought", "Bayes' rules" meets "Bayes rule" and "T-5" meets "T5". Two
    words that merely share a stem ("news" and "new", "physics" and "physic", "bias" and "bia") stay different."""
    text = re.sub(r"[\u2019']s?\b|[\u2019']", "", term.lower()) if re.search(r"[\u2019']", term) else term.lower()
    text = re.sub(r"(?<=[a-z])-(?=\d)|(?<=\d)-(?=[a-z])", "", text)
    return " ".join(_singular(w) for w in re.split(r"[\s\-]+", text) if w)


def _is_fragment(words, term):
    """Whether a phrase is a clause fragment, a conjunction of two things or academic filler rather than one term: a finite verb, a conjunction, filler, a generic word (_GENERIC_WORDS) or a function word inside it other than "of"
    ("mixtral with llama", "parameters per token", "exemplars for full": two things joined by a preposition; "mixture of experts" is one)."""
    if any(w in _GENERIC_WORDS for w in words) or any(w in _STOP and w != "of" for w in words[1:-1]):
        return True
    last, first = words[-1], words[0]
    if last in _GENERIC_HEADS or (last.endswith("ed") and len(last) > 4 and "-" not in last) or (first.endswith("ing") and "-" not in first and last.endswith("s") and not last.endswith("ss")):
        return True  # "models trained" ends in a participle; "loading keys" is a gerund and a plural noun, "sampling temperature" and "rolling buffer cache" are not
    if any(w in _VERBS for w in words) or any(w in _CONJUNCTIONS for w in words) or " ".join(words) in _FILLER:
        return True
    return words[0] in _FILLER_WORDS or any(w.endswith("-") for w in words)  # a word cut at a line end ("atten- tion")


def _usable(term):
    words = term.lower().split()
    if len(words) > 1 and _is_fragment(words, term):
        return False
    return 4 <= len(term) <= 50 and not any(char.isdigit() for char in term) and words[0] not in _STOP and words[-1] not in _STOP and not all(w in _STOP for w in words)


def _known_terms():
    from backend.concepts.concept_registry import ConceptRegistry

    terms = {term.lower() for concept in ConceptRegistry().all() for term in (concept.name, *concept.aliases)}
    return terms | {_norm(term) for term in terms}  # the plural or hyphen-free spelling of a known term is the known term


def _initials_match(phrase, acronym):
    from backend.abbreviations import align

    words = phrase.split()
    return align(words, acronym) is not None or align(words, acronym.upper()) is not None


def _aligned(words, acronym):
    """The words an abbreviation really stands for: the shortest ending of `words` (at least two words) whose initials spell the abbreviation (backend/abbreviations.py), else `words` as they are. "preferences using reinforcement
    learning (RL)" is "reinforcement learning (RL)"; the words before it were the sentence's, not the term's."""
    from backend.abbreviations import align

    return align(words, acronym if letters_ok(acronym) else acronym.upper(), min_words=2) or words


def letters_ok(acronym):
    return sum(c.isupper() for c in acronym) >= 2


def _part_of_known(phrase, known):
    """Whether `phrase` is a strict word-for-word part of a term the registry already knows (\"large language\" in \"large language model\"): a fragment of a known term, not a new one."""
    padded = f" {_norm(phrase)} "
    return any(padded in f" {term} " and term != _norm(phrase) for term in known if " " in term)


def accepts(term, known=None):
    """Whether `term` would be proposed as a candidate on its wording alone: usable (no clause fragment, conjunction or filler) and not a registry concept in any plural or hyphen spelling."""
    known = _known_terms() if known is None else known
    return _usable(term) and term.lower() not in known and _norm(term) not in known


def find(paper, known=None, limit=MAX_CANDIDATES):
    """[{term, score, reason, mentions, sentence, page_number, section}] ranked best first, at most `limit`. `known`: lower-case terms to leave out (default: the registry)."""
    known = _known_terms() if known is None else known
    paragraphs = [p for p in getattr(paper, "paragraphs", []) if not _BACK.match(p.section_title or "")]
    found: dict[str, Any] = {}

    def add(term, reason, weight, sentence, paragraph, acronym=None):
        term = " ".join(term.split())
        key = term.lower()
        if not _usable(term) or key in known or _norm(term) in known or (acronym and acronym.lower() in known):
            return
        entry = found.setdefault(key, {"term": term, "definition": 0, "reasons": [], "sentence": sentence, "page_number": paragraph.page_number, "section": paragraph.section_title})
        if weight and reason not in entry["reasons"]:
            entry["definition"] += weight
            entry["reasons"].append(reason)
            if weight > 0:
                entry["sentence"], entry["page_number"], entry["section"] = sentence, paragraph.page_number, paragraph.section_title

    for paragraph in paragraphs:
        for sentence in split_sentences(" ".join((paragraph.content or "").split())):
            for match in _ABBREVIATED.finditer(sentence):
                phrase = " ".join(match.group(1).split())
                words = phrase.split()
                while words and words[0].lower() in _STOP:  # "the natural selection" -> "natural selection"
                    words.pop(0)
                if len(words) >= 2 and _initials_match(" ".join(words), match.group(2)):
                    words = _aligned(words, match.group(2))
                    add(" ".join(words), f"defined with its abbreviation ({match.group(2)})", 3, sentence, paragraph, match.group(2))
            for match in _NAMED.finditer(sentence):
                add(match.group(1), "named by the paper as a term", 2, sentence, paragraph)
            for match in _WE_CALL.finditer(sentence):
                add(match.group(1), "named by the paper as a term", 2, sentence, paragraph)
            for match in _DEFINED.finditer(sentence):
                add(match.group(1), "defined by the paper", 3, sentence, paragraph)
    text = [(p, " ".join((p.content or "").lower().replace("­", "").split())) for p in paragraphs]
    counts: dict[str, Any] = {}
    spread: dict[str, Any] = {}
    for position, (paragraph, lowered) in enumerate(text):
        for chunk in re.split(r"[.,;:!?()\[\]\"\u201c\u201d]", lowered):  # a phrase never runs across punctuation, so it is a real substring of the paragraph
            words = chunk.split()
            for size in (2, 3):
                for i in range(len(words) - size + 1):
                    gram = words[i:i + size]
                    if not all(re.fullmatch(r"[a-z][a-z\-]{2,}", w) for w in gram) or gram[0] in _STOP or gram[-1] in _STOP or any(w in ("the", "a", "an") for w in gram[1:-1]):
                        continue
                    phrase = " ".join(gram)
                    counts[phrase] = counts.get(phrase, 0) + 1
                    spread.setdefault(phrase, set()).add(position)
    for phrase, count in counts.items():
        if count >= MIN_MENTIONS and len(spread[phrase]) >= MIN_PARAGRAPHS and phrase not in known and _norm(phrase) not in known and _usable(phrase) and not _part_of_known(phrase, known):
            first = next((p for p, lowered in text if phrase in lowered), None)
            if first is None:
                continue
            sentence = next((s for s in split_sentences(" ".join(first.content.split())) if phrase in s.lower()), "")
            if sentence:
                entry = found.setdefault(phrase, {"term": phrase, "definition": 0, "reasons": [], "sentence": sentence, "page_number": first.page_number, "section": first.section_title})
                entry["reasons"].append(f"repeated: {count} mentions in {len(spread[phrase])} paragraphs")
    ranked = []
    for key, entry in found.items():
        mentions = sum(lowered.count(key) for _, lowered in text)
        inside = sum(1 for other in found if other != key and key in other and found[other]["definition"] >= entry["definition"] and (found[other]["definition"] or counts.get(other, 0) >= MIN_MENTIONS))
        if inside and not entry["definition"]:
            continue  # "natural" "selection" parts of a longer candidate: the longer phrase is the term
        places = len({p.section_title for p, lowered in text if key in lowered})
        ranked.append({"term": entry["term"], "score": round(entry["definition"] * 3 + min(mentions, 10) + places, 2), "reason": "; ".join(entry["reasons"]), "mentions": mentions,
                       "sentence": entry["sentence"], "page_number": entry["page_number"], "section": entry["section"]})
    chosen = sorted(merge_variants(ranked), key=lambda c: (-c["score"], c["term"]))[:limit]
    index = registry_index()
    for item in chosen:  # a suggestion only: the candidate stays as the paper wrote it and the registry is never changed
        item["registry_suggestions"] = map_to_registry(item["term"], item.get("sentence", ""), index)
    return chosen


def registry_index():
    """[(normalised words, concept name, "name" or "alias")] of every registry concept and alias."""
    from backend.concepts.concept_registry import ConceptRegistry

    return [(tuple(_norm(label).split()), concept.name, via) for concept in ConceptRegistry().all() for label, via in [(concept.name, "name"), *((alias, "alias") for alias in concept.aliases)] if label]


def map_to_registry(term, sentence="", index=None):
    """Registry concepts a candidate phrase may correspond to, as suggestions: [{phrase, concept, via, relation, sentence}]. `phrase` is the candidate exactly as the paper wrote it and `sentence` the paper's sentence for it.
    relation: "same_as" (the phrase and a concept's name or alias are the same after normalisation), "contains" (the phrase contains the concept as whole words: a possibly more specific idea) or "contained_in" (the phrase is
    a whole-word part of a longer concept name). Nothing is merged or written: a person decides whether a suggestion is the same concept."""
    index = registry_index() if index is None else index
    words = tuple(_norm(term).split())
    found, seen = [], set()
    for label, concept, via in index:
        if not label or not words:
            continue
        if label == words:
            relation = "same_as"
        elif len(label) < len(words) and _within(label, words):
            relation = "contains"
        elif len(words) < len(label) and len(words) >= 2 and _within(words, label):
            relation = "contained_in"
        else:
            continue
        if (concept, relation) not in seen:
            seen.add((concept, relation))
            found.append({"phrase": term, "concept": concept, "via": via, "relation": relation, "sentence": sentence})
    return sorted(found, key=lambda m: ("same_as", "contains", "contained_in").index(m["relation"]))


def _within(part, whole):
    return any(whole[i:i + len(part)] == part for i in range(len(whole) - len(part) + 1))


def merge_variants(ranked):
    """One candidate per term: spellings that normalise alike (plural and singular, hyphen or space: "reward function", "reward functions") are one term. The merged candidate keeps the best-scored spelling's
    sentence and page, the highest score and mention count (a singular's count already includes its plural as a substring, so counts are not added), every reason once, and lists the other spellings as `variants`."""
    groups: dict[str, Any] = {}
    for item in ranked:
        groups.setdefault(_norm(item["term"]), []).append(item)
    merged = []
    for items in groups.values():
        items = sorted(items, key=lambda c: (-c["score"], -c["mentions"], c["term"]))
        best = dict(items[0])
        if len(items) > 1:
            reasons = list(dict.fromkeys(r for item in items for r in item["reason"].split("; ") if r))
            best.update({"reason": "; ".join(reasons), "mentions": max(item["mentions"] for item in items), "variants": [item["term"] for item in items[1:]]})
        merged.append(best)
    return merged
