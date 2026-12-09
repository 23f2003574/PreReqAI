"""Claim-level support for a model-written answer: does what each sentence of the answer says follow from the passages it cites?

This is RULE-BASED CHECKING, NOT SEMANTIC ENTAILMENT and not a language model. A claim (a sentence of the answer with at least MIN_TERMS content terms) is supported only when ALL of these hold against the cited passages (plus the facts the model was given):
* coverage: at least MIN_COVERAGE of its content terms (stemmed, a term's synonyms from backend/retrieval.SYNONYMS counting as the same) occur in the passages or the given facts, and at least two occur in the passages themselves, so a sentence that only repeats the question is not support;
* entities: every acronym, capitalised name, token with a digit and registry concept it names occurs in the passages or the given facts;
* polarity: its negation (not, no, never, without, cannot...) agrees with the passage sentence it overlaps most, and it does not use the opposite of a word that sentence uses (more/less, higher/lower, increase/decrease, ...: ANTONYMS);
* scope: a universal or absolute word it uses (always, never, every, only, guarantee, ...) appears in the passages too.
Keyword overlap alone is never taken as proof: a flipped negation, an antonym, a swapped entity or an added claim fails even when most of the words match. What this cannot do: a paraphrase that changes the meaning without changing any of these (a swapped relation between two entities that are both named, a changed causal direction) passes. A failed claim makes the whole answer ungrounded, so the tutor abstains."""
from typing import Any
import re

from backend.sentences import split_sentences

MIN_TERMS, MIN_COVERAGE, MAX_NOVEL = 3, 0.6, 0.25  # a claim may use words the passages do not (a paraphrase does), but not more than MAX_NOVEL of its content terms: an added claim is new words
PREFIX = 5  # two terms that share their first 5 letters are one term (generalize, generalizes; evaluate, evaluated)
EQUIVALENTS = (("help", "benefit", "assist"), ("learn", "train", "fit", "match"), ("prevent", "keep", "retain", "preserve"), ("send", "route", "direct"), ("little", "modest", "small", "slight"), ("one", "single", "same"),
               ("frozen", "freez", "fixed"), ("close", "closely", "near"), ("normal", "normalis", "normaliz"), ("add", "added", "adds", "extra"), ("through", "along", "via"), ("each", "every", "all"), ("highest", "best", "top"), ("inject", "add", "insert"))
_NEGATION = re.compile(r"\b(?:not|no|never|neither|nor|without|cannot|can't|isn't|aren't|doesn't|don't|didn't|won't|fails?\s+to|unable|lack(?:s|ing)?|poorly|worse|unable|fails?|rather\s+than|instead\s+of)\b|n't\b", re.IGNORECASE)
_SCOPE = re.compile(r"\b(?:always|everything|none|nothing|guarantee[sd]?|impossible|proves?|entirely|completely|solely|best)\b", re.IGNORECASE)
_ENTITY = re.compile(r"\b[A-Z]{2,}[A-Za-z]*\b|\b[A-Za-z]*\d[A-Za-z0-9]*\b")
_CAPITALISED = re.compile(r"(?<![.!?]\s)(?<!^)\b[A-Z][a-z]+(?:-[A-Z][a-z]+)*\b")
ANTONYMS = (("higher", "lower"), ("more", "less"), ("larger", "smaller"), ("increase", "decrease"), ("increases", "decreases"), ("better", "worse"), ("faster", "slower"), ("before", "after"),
            ("close", "far"), ("closer", "farther"), ("improve", "degrade"), ("improves", "degrades"), ("large", "small"), ("high", "low"), ("add", "remove"), ("adds", "removes"), ("freeze", "update"),
            ("freezes", "updates"), ("frozen", "updated"), ("modest", "large"), ("well", "poorly"), ("generalizes", "overfits"), ("training", "inference"), ("shares", "separate"), ("shares", "own"), ("share", "own"), ("keeps", "pushes"),
            ("prevents", "pushes"), ("directly", "first"), ("without", "with"), ("smaller", "larger"), ("concatenate", "add"), ("concatenate", "adds"), ("concatenates", "adds"), ("block", "flow"), ("blocks", "flows"), ("blocks", "carries"), ("ignores", "uses"), ("ignore", "use"))


# Words that say a quantity or position goes UP or DOWN. A claim and its best passage sentence that use words of opposite groups (and none of the same group) disagree on direction: "exceeds" against "falls below", "reduces"
# against "increases", "highest" against "lowest". This is a direction lexicon, not a list of pairs: any word of one group opposes any word of the other.
_UP = frozenset("increase increases increased increasing raise raises raised higher highest larger largest more most above exceed exceeds exceeded rise rises grow grows boost boosts boosted greater greatest".split())
_DOWN = frozenset("decrease decreases decreased decreasing reduce reduces reduced reducing lower lowest smaller smallest less least below fall falls fell drop drops dropped shrink shrinks fewer minimal minimum lessen lessens".split())


def _direction_clash(claim_list, best_list):
    """"up/down" (or "down/up") when the words that only the claim uses are of one direction group and the words that only the passage sentence uses are of the other; words both share are ignored ("a larger batch
    increases" against "a larger batch reduces" differs in increases/reduces, not in larger). "" otherwise."""
    claim_only, best_only = set(claim_list) - set(best_list), set(best_list) - set(claim_list)
    if _UP & claim_only and not _DOWN & claim_only and _DOWN & best_only and not _UP & best_only:
        return "up/down"
    if _DOWN & claim_only and not _UP & claim_only and _UP & best_only and not _DOWN & best_only:
        return "down/up"
    return ""


def _terms(text):
    from backend.session.context_retriever import _terms as terms

    return {t for t in terms(text) if t not in _IGNORED}


def _synonym_map():
    from backend.retrieval import SYNONYMS
    from backend.session.context_retriever import _stem

    groups: dict[str, Any] = {}
    for group in SYNONYMS:
        stems = frozenset(_stem(word) for word in group)
        for stem in stems:
            groups.setdefault(stem, set()).update(stems)
    return groups


def _same(a, b):
    return a == b or (len(a) >= PREFIX and len(b) >= PREFIX and a[:PREFIX] == b[:PREFIX]) or any(a.startswith(x[:4]) and b.startswith(y[:4]) for group in EQUIVALENTS for x in group for y in group)


def _present(term, terms, synonyms):
    return any(_same(term, other) for other in terms) or bool({term, *synonyms.get(term, ())} & terms)


def _acronym_ok(entity, support, registry_aliases):
    """An acronym the passages do not spell as such is fine when it is a registered alias of a concept they name, or the initials of a run of their words (GQA: Grouped-Query Attention)."""
    letters = entity.lower()
    if any(letters == alias.lower() and name.lower() in support.lower() for name, aliases in registry_aliases for alias in aliases):
        return True
    words = re.findall(r"[A-Za-z]+", support)
    return any("".join(w[0].lower() for w in words[i:i + len(letters)]) == letters for i in range(len(words)))


_PREVENTS = re.compile(r"\b(?:prevents?|avoids?|stops?|keeps?\s+\w+\s+from|prohibits?|rules? out)\b", re.IGNORECASE)
_EXPLICIT_NOT = re.compile(r"\b(?:not|never|no|cannot)\b|n't\b", re.IGNORECASE)


def _clash_cancelled(clash, claim, claim_list, best_list):
    """An antonym clash is a double negation, not a contradiction, when the claim negates the opposite word it uses: a preventing verb before it ("prevents ... moving far" for "keeps ... close"), or an explicit
    negation in a claim that also uses the passage's own word ("does not generalize" for "generalizes poorly")."""
    pair = clash.split("/")
    used_by_claim = [w for w in pair if w in claim_list]
    used_by_best = [w for w in pair if w in best_list]
    if _PREVENTS.search(claim) and used_by_claim and not _PREVENTS.search(" ".join(best_list)):
        return True
    return bool(_EXPLICIT_NOT.search(claim)) and any(len(w) >= 5 and any(c[:5] == w[:5] for c in claim_list) for w in used_by_best if w not in used_by_claim or True) and bool(_NEGATION.search(" ".join(best_list)))


_WH = re.compile(r"\b(?:how|what|which|whether|why)\s+([^,.;]+)", re.IGNORECASE)


def _wh_mismatch(claim, support_terms, synonyms):
    """The content terms of a claim's how/what/which/whether clause that the passages do not have ("predict how long a response is" for "predict which of two responses humans prefer"): the object of a
    verb changed while the verb and its subject are kept. Empty when the clause is absent or every term of it occurs in the passages."""
    match = _WH.search(claim)
    if not match:
        return ""
    missing = sorted(t for t in _terms(match.group(1)) if not _present(t, support_terms, synonyms))
    return ", ".join(missing)


def claims_of(answer):
    """The sentences of an answer that make a claim: not a question and with at least MIN_TERMS content terms."""
    return [sentence for sentence in split_sentences(" ".join(str(answer).split())) if not sentence.rstrip().endswith("?") and len(_terms(sentence)) >= MIN_TERMS]


_IGNORED = frozenset({"ones", "one", "ones", "thing", "things", "something", "moving", "move", "moves"})  # stand-ins for a noun the sentence already named
_COMPARATOR = re.compile(r"\b(?:than|but|whereas|while|versus|rather)\b", re.IGNORECASE)
_QUANTITY = re.compile(r"\b(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|single|pair)\b", re.IGNORECASE)
_ALL_OF = re.compile(r"\ball\s+of\b", re.IGNORECASE)


def _words(text):
    return set(re.findall(r"[a-z]+", text.lower()))


def check(answer, passages, known_text=""):
    """[problem] for the claims of `answer` that the cited `passages` (sentences) and the given facts do not support; [] when every claim is supported. A problem says which claim failed and why.
    Use `assess` for the typed verdict of every claim."""
    return [item["reason"] for item in assess(answer, passages, known_text) if item["verdict"] != SUPPORTED]


SUPPORTED, CONTRADICTED, INSUFFICIENT = "supported", "contradicted", "insufficient_evidence"
VERDICTS = (SUPPORTED, CONTRADICTED, INSUFFICIENT)


def assess(answer, passages, known_text=""):
    """[{claim, verdict, reason}] for every claim of `answer`, the verdict one of VERDICTS. The meaning of each, all from rules and none from a similarity score:
    * contradicted: a cited passage sentence that best matches the claim says the opposite (a negation the claim lacks or adds, an antonym, a reversed comparison, a different object of the same verb, "all" where the
      passage counts a number). The passages DO speak to the claim and disagree.
    * insufficient_evidence: the passages do not say it (too few of its terms or an entity it names are absent, it adds terms, or it claims more than the passages say). Nothing in them disagrees; they just do not back it.
    * supported: neither. This is rule-based checking, not semantic entailment: supported means no rule found a problem, and a claim is never supported merely because no contradiction was found (every rule for
      insufficient evidence must also pass)."""
    failed: dict[str, Any] = {}

    def fail(kind, reason):
        failed.setdefault(claim, {"claim": claim, "verdict": kind, "reason": reason})
    support = " ".join(passages)
    support_terms, known_terms, support_words, known_words = _terms(support), _terms(known_text), _words(support), _words(known_text)
    support_lower, known_lower = support.lower(), known_text.lower()
    synonyms = _synonym_map()
    registry = _registry_names()
    aliases = [(c.name, c.aliases) for c in _registry()]
    for claim in claims_of(answer):
        terms = _terms(claim)
        in_passages = {t for t in terms if _present(t, support_terms, synonyms)}
        covered = in_passages | {t for t in terms if _present(t, known_terms, synonyms)}
        if len(covered) / len(terms) < MIN_COVERAGE or len(in_passages) < min(2, len(terms)):
            fail("insufficient_evidence", f"{claim!r} is not covered by the cited passages ({len(in_passages)} of {len(terms)} of its terms occur in them)")
            continue
        entities = {m.group(0).lower() for m in _ENTITY.finditer(claim)} | {m.group(0).lower() for m in _CAPITALISED.finditer(claim)} | {n.lower() for n in registry if re.search(rf"(?<![A-Za-z]){re.escape(n)}(?![A-Za-z])", claim, re.IGNORECASE)}
        missing = sorted(e for e in entities if e not in support_lower and e not in known_lower and e.rstrip("s") not in support_lower and not (e.isalpha() and len(e) <= 6 and _acronym_ok(e, support + " " + known_text, aliases)))
        if missing:
            fail("insufficient_evidence", f"{claim!r} names {', '.join(missing)}, which the cited passages do not mention")
            continue
        sentences = [s for passage in passages for s in split_sentences(" ".join(passage.split()))] or [support]
        best = max(sentences, key=lambda s: len(terms & _terms(s)))
        if bool(_NEGATION.search(claim)) != bool(_NEGATION.search(best)) and not _NEGATION.search(known_text[:0]):
            fail("contradicted", f"{claim!r} differs in polarity (negation) from the passage sentence {best!r}")
            continue
        claim_list, best_list = re.findall(r"[a-z]+", claim.lower()), re.findall(r"[a-z]+", best.lower())
        clash = next((f"{a}/{b}" for a, b in ANTONYMS if (a in claim_list or b in claim_list) and (a in best_list or b in best_list)
                      and (claim_list.count(a), claim_list.count(b)) != (best_list.count(a), best_list.count(b))), None)
        flipped = next((f"{a}/{b}" for a, b in ANTONYMS if _COMPARATOR.search(claim) and _COMPARATOR.search(best) and all(w in claim_list and w in best_list for w in (a, b)) and (claim_list.index(a) < claim_list.index(b)) != (best_list.index(a) < best_list.index(b))), None)
        clash = clash or _direction_clash(claim_list, best_list) or None
        if clash and "/" in clash and clash not in ("up/down", "down/up") and _clash_cancelled(clash, claim, claim_list, best_list):
            clash = None  # "prevents moving far" says close, "does not generalize" says overfits: the claim negates the opposite word it uses
        if clash or flipped:
            fail("contradicted", f"{claim!r} uses the opposite ({clash or flipped}) of the passage sentence {best!r}")
            continue
        wh = _wh_mismatch(claim, support_terms, synonyms)
        if wh:
            fail("contradicted", f"{claim!r} says what is predicted or decided with terms the passages do not give for it ({wh})")
            continue
        negated_opposite = {t for t in terms if _PREVENTS.search(claim) and any(t == a[:len(t)] or a.startswith(t) for a, b in ANTONYMS for w in (a, b) if w.startswith(t) and _present(b if w == a else a, support_terms, synonyms))}
        novel = [t for t in terms if t not in covered and t not in negated_opposite]
        if len(novel) / len(terms) > MAX_NOVEL:
            fail("insufficient_evidence", f"{claim!r} adds terms the passages do not have ({', '.join(sorted(novel))})")
            continue
        if _ALL_OF.search(claim) and _QUANTITY.search(best) and not _ALL_OF.search(best):
            fail("contradicted", f"{claim!r} says all where the passage sentence {best!r} counts a number")
            continue
        loose = [w.lower() for w in _SCOPE.findall(claim) if w.lower() not in support_words and w.lower() not in known_words]
        if loose:
            fail("insufficient_evidence", f"{claim!r} claims more than the passages say ({', '.join(sorted(set(loose)))})")
    sentences = [s for passage in passages for s in split_sentences(" ".join(passage.split()))] or [support]
    for item in failed.values():
        if item["verdict"] == INSUFFICIENT and _opposes(item["claim"], sentences):
            item["verdict"] = CONTRADICTED  # the claim was first stopped for want of coverage, but the passage sentence it overlaps most says the opposite: that is a contradiction, not a gap
    return [failed.get(c) or {"claim": c, "verdict": SUPPORTED, "reason": ""} for c in claims_of(answer)]


def _opposes(claim, sentences):
    """True when the passage sentence that shares the most content terms with the claim (at least three) differs in negation or in direction (up/down words)."""
    terms = _terms(claim)
    best = max(sentences, key=lambda sentence: len(terms & _terms(sentence)))
    if len(terms & _terms(best)) < 3:
        return False
    claim_list, best_list = re.findall(r"[a-z]+", claim.lower()), re.findall(r"[a-z]+", best.lower())
    return bool(_NEGATION.search(claim)) != bool(_NEGATION.search(best)) or bool(_direction_clash(claim_list, best_list))


def _registry():
    from backend.concepts.concept_registry import ConceptRegistry

    return list(ConceptRegistry().all())


def _registry_names():
    from backend.concepts.concept_registry import ConceptRegistry

    return [c.name for c in ConceptRegistry().all() if len(c.name) > 3]
