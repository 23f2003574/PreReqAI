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
               ("frozen", "freez", "fixed"), ("close", "closely", "near"), ("normal", "normalis", "normaliz"), ("add", "added", "adds", "extra"), ("through", "along", "via"), ("each", "every", "all"), ("highest", "best", "top"), ("inject", "add", "insert"), ("length", "size"), ("last", "lasts", "lasting", "train", "trains", "trained", "training"))
# "worse" is a comparative ("perform worse"), not a negation (26 Dec 2026); "poorly" stays: "generalizes poorly" restates "does not generalize"
_NEGATION = re.compile(r"\b(?:not|no|never|neither|nor|without|cannot|can't|isn't|aren't|doesn't|don't|didn't|won't|fails?\s+to|unable|lack(?:s|ing)?|poorly|unable|fails?|rather\s+than|instead\s+of)\b|n't\b", re.IGNORECASE)
_SCOPE = re.compile(r"\b(?:always|everything|none|nothing|guarantee[sd]?|impossible|proves?|entirely|completely|solely|best|(?<!not )(?<!not just )only(?!\s+(?:\d|one\b|two\b|a\s+(?:few|little|bit|handful)|slightly|marginally|modestly\b)))\b", re.IGNORECASE)
_ENTITY = re.compile(r"\b[A-Z]{2,}[A-Za-z]*\b|\b[A-Za-z]*\d[A-Za-z0-9]*\b")
_CAPITALISED = re.compile(r"(?<![.!?]\s)(?<!^)\b[A-Z][a-z]+(?:-[A-Z][a-z]+)*\b")
ANTONYMS = (("higher", "lower"), ("more", "less"), ("larger", "smaller"), ("increase", "decrease"), ("increases", "decreases"), ("better", "worse"), ("faster", "slower"), ("before", "after"),
            ("close", "far"), ("closer", "farther"), ("improve", "degrade"), ("improves", "degrades"), ("large", "small"), ("high", "low"), ("add", "remove"), ("adds", "removes"), ("freeze", "update"),
            ("freezes", "updates"), ("frozen", "updated"), ("modest", "large"), ("well", "poorly"), ("generalizes", "overfits"), ("training", "inference"), ("shares", "separate"), ("shares", "own"), ("share", "own"), ("keeps", "pushes"),
            ("prevents", "pushes"), ("directly", "first"), ("without", "with"), ("smaller", "larger"), ("concatenate", "add"), ("concatenate", "adds"), ("concatenates", "adds"), ("block", "flow"), ("blocks", "flows"), ("blocks", "carries"), ("ignores", "uses"), ("ignore", "use"),
            # opposed roles, data and objectives of a neural-network paper (15 Dec 2026): a claim that gives one the passage's role to the other
            ("encoder", "decoder"), ("keys", "queries"), ("preferred", "rejected"), ("chosen", "rejected"), ("winning", "losing"), ("sparse", "dense"), ("local", "global"), ("causal", "bidirectional"),
            ("online", "offline"), ("maximize", "minimize"), ("maximizes", "minimizes"), ("maximized", "minimized"), ("maximising", "minimising"), ("maximizing", "minimizing"), ("maximised", "minimised"), ("maximise", "minimise"), ("maximises", "minimises"), ("positive", "negative"), ("closer", "further"),
            ("requires", "eliminates"), ("requires", "avoids"), ("requires", "removes"), ("supervised", "unsupervised"),
            ("encourages", "prevents"), ("encourage", "prevent"), ("encourages", "discourages"), ("cause", "correlated"), ("causes", "correlated"), ("caused", "correlated"),
            # 21 Dec 2026: stability and timing (whether a thing is tuned or frozen, trained from scratch or pretrained, and who wrote it depends on which thing is meant: see _state_clash)
            ("stable", "unstable"), ("deterministic", "stochastic"), ("synchronous", "asynchronous"),
            # 24 Dec 2026: the direction of an effect ("improves accuracy" against "hurts accuracy"), and a collapse against a stable run
            ("improves", "hurts"), ("improve", "hurt"), ("improved", "hurt"), ("improves", "worsens"), ("improve", "worsen"), ("improved", "worsened"), ("helps", "harms"), ("help", "harm"),
            ("helped", "harmed"), ("collapses", "stable"), ("collapse", "stable"), ("collapsed", "stable"),
            # 24 Dec 2026: a term added to a quantity against one subtracted from (or removed from) it ("the KL penalty is added to the reward")
            ("added", "subtracted"), ("add", "subtract"), ("adds", "subtracts"), ("adding", "subtracting"), ("added", "removed"))  # 16 Dec 2026: "encourages drift" against "prevents drift"


# Words that say a quantity or position goes UP or DOWN. A claim and its best passage sentence that use words of opposite groups (and none of the same group) disagree on direction: "exceeds" against "falls below", "reduces"
# against "increases", "highest" against "lowest". This is a direction lexicon, not a list of pairs: any word of one group opposes any word of the other.
_UP = frozenset("increase increases increased increasing raise raises raised higher highest larger largest more most above exceed exceeds exceeded rise rises rose risen rising grow grows boost boosts boosted greater greatest".split())
_DOWN = frozenset("decrease decreases decreased decreasing reduce reduces reduced reducing lower lowest smaller smallest less least below fall falls fell fallen falling drop drops dropped shrink shrinks fewer minimal minimum lessen lessens".split())


_NEGATING_VERBS = re.compile(r"\b(?:avoid(?:s|ed|ing)?|bypass(?:es|ed|ing)?|forgo(?:es)?|forgoing|dispens(?:e|es|ed|ing)\s+with|do(?:es)?\s+away\s+with|omit(?:s|ted|ting)?|skip(?:s|ped|ping)?|obviat(?:e|es|ed|ing)|unaffected\s+by|independent\s+of|invariant\s+(?:to|under)|insensitive\s+to|regardless\s+of)\b", re.IGNORECASE)  # verbs that state an absence: "avoids fitting X" says what "does not require fitting X" says


def _negated(text):
    """Whether `text` negates what it states. A negating verb (avoids, bypasses, omits...) is a negation, and it cancels an explicit one: "does not avoid X" affirms X (20 Dec 2026)."""
    verbs = len(_NEGATING_VERBS.findall(text))
    return bool(_NEGATION.search(text)) != bool(verbs % 2)


_FREE_OF = re.compile(r"\b(?:(?:is|are|was|were|remains?|stays?)\s+)?(?:unaffected\s+by|independent\s+of|invariant\s+(?:to|under)|insensitive\s+to|(?:does|do|did)\s+not\s+(?:depend\s+on|vary\s+with|change\s+with|scale\s+with|improve\s+with)|(?:has|have)\s+no\s+(?:relationship|relation|dependence)\s+(?:with|on|to)|regardless\s+of)\s+(?P<o>[^,.;]+)", re.IGNORECASE)
_TIED_TO = re.compile(r"(?<!not )(?<!n't )(?<!no )\b(?:improv(?:es|ed)|increas(?:es|ed)|grow(?:s|n)?|scal(?:es|ed)|depend(?:s|ed)|vary|varies|varied|change[sd]?|rise[sn]?|gets?\s+better|degrad(?:es|ed)|decreas(?:es|ed)|decline[sd]?)\s+(?:strongly\s+|steadily\s+|monotonically\s+|predictably\s+)?(?:with|on|as|according\s+to|by)\s+(?P<o>[^,.;]+)", re.IGNORECASE)


def _dependence_clash(claim, best):
    """True when one side says a quantity does not depend on X (unaffected by, independent of, regardless of) and the other says it moves with the same X (improves with, scales with, depends on): the subject and the X must both be shared, so
    the pair is a relation they disagree on and not two unrelated statements. A structural rule over two relation classes, not a list of word pairs (20 Dec 2026)."""
    for free, tied in ((claim, best), (best, claim)):
        f, t = _FREE_OF.search(free), _TIED_TO.search(tied)
        if not (f and t):
            continue
        shared = _terms(f.group("o")) & _terms(t.group("o"))
        subject = _terms(free[:f.start()]) & _terms(tied[:t.start()])
        if shared and subject:
            return True
    return False


_MEASURE_QUALIFIERS = {"peak": "max", "maximum": "max", "max": "max", "highest": "max", "minimum": "min", "min": "min", "lowest": "min", "average": "avg", "mean": "avg", "median": "med", "total": "total", "overall": "total", "active": "active", "activated": "active"}
_MEASURE_WORD = re.compile(r"\b(" + "|".join(_MEASURE_QUALIFIERS) + r")\b", re.IGNORECASE)
_KL = re.compile(r"\bKL\b|kullback", re.IGNORECASE)
_ENTROPY = re.compile(r"(?<!cross-)(?<!cross )\bentropy\b", re.IGNORECASE)


def _measure_values(sentence):
    """[(qualifiers, value)] one per number a clause states: 'the average memory is 10 GB and the peak memory is 16 GB' -> [({avg}, 10), ({max}, 16)]. A qualifier binds to the numbers of its own clause only."""
    found = []
    for clause in _CLAUSE_SPLIT.split(str(sentence)):
        qualifiers = {_MEASURE_QUALIFIERS[w.lower()] for w in _MEASURE_WORD.findall(clause)}
        for (kind, value, _relation, _approx, _noun), _written in _quantities(clause):
            found.append((qualifiers, value))
        found.extend((qualifiers, value) for value in _scientific(clause))  # 1e-4 and 3 x 10^-5 are measured values too (21 Dec 2026)
    return found


def _qualifier_clash(claim, sentences):
    """True when every passage clause that states a claimed value qualifies it differently from the claim (the claim's 'peak 10 GB' against 'average 10 GB, peak 16 GB'): a value belongs to the measurement it was stated for, and
    another measurement that happens to share the number does not support it (20 Dec 2026)."""
    stated = [pair for s in sentences for pair in _measure_values(s)]
    for qualifiers, value in _measure_values(claim):
        if not qualifiers:
            continue
        same = [q for q, v in stated if abs(v - value) <= 1e-9 * max(1.0, abs(value))]
        if same and not any(qualifiers & q for q in same) and all(q for q in same):
            return True
    return False


def _constraint_clash(claim, sentence):
    """True when the claim names a KL term where the sentence names an entropy term (or the reverse) and neither names both: two different regularisers are not one (20 Dec 2026)."""
    kinds = lambda text: {name for name, pattern in (("kl", _KL), ("entropy", _ENTROPY)) if pattern.search(text)}
    mine, theirs = kinds(claim), kinds(sentence)
    return bool(mine) and bool(theirs) and not (mine & theirs)


_FAMILIES = {  # sets of alternatives that one model setting takes one of at a time; a family exists only where the choice is exclusive in the setting it names
    "position embedding": ("embedding|encoding", {"absolute": r"absolute|sinusoidal|fixed", "learned": r"learn(?:ed|able)", "rotary": r"rotary|RoPE", "relative": r"relative", "ALiBi": r"ALiBi"}),
    "optimizer": ("optimi[sz]er", {"Adam": r"Adam", "AdamW": r"AdamW", "SGD": r"SGD|stochastic gradient descent", "RMSprop": r"RMSprop", "Adagrad": r"Adagrad", "Adafactor": r"Adafactor", "Lion": r"Lion"}),
    "normalisation": ("normali[sz]ation|norm", {"layer": r"layer", "batch": r"batch", "RMS": r"RMS", "group": r"group"}),
    "activation": ("activation|nonlinearity", {"ReLU": r"ReLU", "GELU": r"GELU", "SwiGLU": r"SwiGLU", "tanh": r"tanh", "sigmoid": r"sigmoid"}),
    "shot setting": ("shot", {"zero": r"(?:zero|0)[- ]shot", "one": r"(?:one|1|single)[- ]shot", "few": r"(?:few|two|three|four|five|[2-9]|\d\d+)[- ]shot"}),
    "policy regime": ("policy", {"on-policy": r"on[- ]policy", "off-policy": r"off[- ]policy"}),
    "licence": ("licen[cs]e[sd]?|licen[cs]ing", {"MIT": r"MIT", "Apache": r"Apache(?:[- ]2(?:\.0)?)?", "BSD": r"BSD", "GPL": r"GPL(?:[- ]?v?[23](?:\.0)?)?", "LGPL": r"LGPL", "AGPL": r"AGPL",
                                                 "Creative Commons": r"CC[- ]BY(?:[- ](?:SA|NC|ND))*(?:[- ]\d\.\d)?|Creative\s+Commons|CC0"}),  # 26 Dec 2026
    "granularity": ("per", {"token": r"per[- ]token", "sequence": r"per[- ]sequence", "layer": r"per[- ]layer", "example": r"per[- ](?:example|sample)", "batch": r"per[- ]batch", "head": r"per[- ]head"}),
}
_NEAR_PAIRS = (frozenset({"Adam", "AdamW"}),)  # variants of one another, not alternatives


_LICENSED = {"model": r"models?|weights|checkpoints?", "data": r"data(?:sets?)?|corpus|corpora|benchmarks?", "code": r"code|implementation|software|library"}


def _licensed_subjects(sentence):
    """What a licence sentence is about: the model (its weights), the data, or the code; a dataset and a model can be released under different licences."""
    return {name for name, pattern in _LICENSED.items() if re.search(rf"\b(?:{pattern})\b", sentence, re.IGNORECASE)}


def _family_clash(claim, best):
    """The family and the two members when the claim names one member of a closed family where the passage sentence names a different one (and neither names both): 'absolute position embeddings' against 'rotary position embeddings', 'Adam is the
    optimizer' against 'RMSprop is the optimizer'. The family noun must appear in both sentences, so a member named in another role is never compared (21 Dec 2026)."""
    for family, (noun, members) in _FAMILIES.items():
        if not (re.search(rf"\b(?:{noun})s?\b", claim, re.IGNORECASE) and re.search(rf"\b(?:{noun})s?\b", best, re.IGNORECASE)):
            continue
        mine = {name for name, pattern in members.items() if re.search(rf"(?<![A-Za-z])(?:{pattern})(?![A-Za-z])" if name not in ("Adam",) else r"(?<![A-Za-z])Adam(?![A-Za-z])", claim, re.IGNORECASE if name not in ("Adam", "Lion") else 0)}
        theirs = {name for name, pattern in members.items() if re.search(rf"(?<![A-Za-z])(?:{pattern})(?![A-Za-z])" if name not in ("Adam",) else r"(?<![A-Za-z])Adam(?![A-Za-z])", best, re.IGNORECASE if name not in ("Adam", "Lion") else 0)}
        if family == "licence" and _licensed_subjects(claim) and _licensed_subjects(best) and not _licensed_subjects(claim) & _licensed_subjects(best):
            continue  # the dataset's licence against the model's: two things, each with its own licence
        if mine and theirs and not (mine & theirs) and len(mine) == 1 and len(theirs) == 1 and frozenset(mine | theirs) not in _NEAR_PAIRS:
            return family, next(iter(mine)), next(iter(theirs))
    return None


_SCHEDULE_DIRECTIONS = {"warm-up": re.compile(r"\bwarm(?:s|ed|ing)?[\s-]*up\b|\bwarmup\b|\bramp(?:s|ed|ing)?[\s-]*up\b", re.IGNORECASE),
                        "decay": re.compile(r"(?<!weight\s)\bdecay(?:s|ed|ing)?\b|\banneal(?:s|ed|ing)?\b|\bcool(?:s|ed|ing)?[\s-]*down\b|\bcooldown\b", re.IGNORECASE)}
_SCHEDULED = re.compile(r"\blearning\s+rates?\b|\bLR\b|\btemperature\b|\bKL\s+coefficient\b", re.IGNORECASE)


def _schedule_clash(claim, best):
    """('schedule direction', claimed, stated) when the claim says a setting is warmed up where the passage says the same setting is decayed, or the reverse (24 Dec 2026).
    A passage naming both phases ("warmed up over 150 steps and then decayed", in one sentence or two) backs either, and a different setting (the temperature against the learning rate) is never compared."""
    subject = _SCHEDULED.search(claim)
    if not subject or not re.search(rf"\b{re.escape(subject.group(0))}\b", best, re.IGNORECASE):
        return None
    mine = [name for name, pattern in _SCHEDULE_DIRECTIONS.items() if pattern.search(claim)]
    theirs = [name for name, pattern in _SCHEDULE_DIRECTIONS.items() if pattern.search(best)]
    if len(mine) == 1 and len(theirs) == 1 and mine != theirs:
        return "schedule direction", mine[0], theirs[0]
    return None


_DURATION_UNITS = {"second": 1, "sec": 1, "minute": 60, "min": 60, "hour": 3600, "hr": 3600, "day": 86400, "week": 604800, "month": 2629800, "year": 31557600}
_DURATION: Any = None  # compiled on first use: it needs the number-word pattern defined further down
_SPLITS = {"training": r"train(?:ing)?", "validation": r"validation|dev(?:elopment)?", "test": r"test"}
_SPLIT_NOUN = r"(?:{})\s+(?:set|split|data|examples?|questions?)"
_FILLER = frozenset("took take takes taken lasted lasts last needed need needs".split())


def _durations(text):
    """The durations a text states, in seconds (3 days, 72 hours, two weeks); a bare number with no unit is not one."""
    global _DURATION
    if _DURATION is None:
        _DURATION = re.compile(rf"(?<![\w.])(?P<n>\d+(?:\.\d+)?|{_WORD_NUMBER})\s*-?\s*(?P<u>{'|'.join(sorted(_DURATION_UNITS, key=len, reverse=True))})s?\b", re.IGNORECASE)
    found = set()
    for match in _DURATION.finditer(text):
        raw = match.group("n").lower()
        number = float(raw) if raw[0].isdigit() else number_value(raw)
        if number is not None:
            found.add(number * _DURATION_UNITS[match.group("u").lower()])
    return found


def _unit_clash(claim, sentence):
    """True when the claim and a sentence about the same thing (a shared content word besides the number, the unit and 'took') give durations that never agree in any unit: '3 days' against '3 weeks', '30 seconds' against '30 minutes'.
    The same duration in another unit ('72 hours') is not a clash (21 Dec 2026)."""
    mine, theirs = _durations(claim), _durations(sentence)
    if not (mine and theirs):
        return False
    subject = {t for t in _terms(claim) & _terms(sentence) if not t.isdigit() and t not in _FILLER and not any(t.startswith(u[:3]) for u in _DURATION_UNITS)}
    return bool(subject) and not any(abs(a - b) <= 0.01 * max(a, b) for a in mine for b in theirs)


def _split_clash(claim, sentence):
    """True when the claim gives a count to one dataset split ('the test set has 500 examples') and the sentence gives that same count to a different named split ('the validation set has 500 examples') without naming the claim's split:
    the number belongs to another split, so the claim is wrong about which one it is (21 Dec 2026)."""
    def named(text):
        return {name for name, pattern in _SPLITS.items() if re.search(_SPLIT_NOUN.format(pattern), text, re.IGNORECASE)}
    mine, theirs = named(claim), named(sentence)
    if len(mine) != 1 or len(theirs) != 1 or mine == theirs:
        return False
    numbers = lambda text: {v for (kind, v, *_rest), _w in _quantities(text) if kind == "count"}
    return bool(numbers(claim) & numbers(sentence))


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


MIN_QUANTITY_TERMS = 2  # "GQA uses 6 heads" has two content terms but states a checkable number


def _names_a_value(sentence):
    """Whether a short sentence names a checkable value: a member of a closed family (an optimizer, an activation). A bare acronym is not enough ("GQA helps." stays out), only a value another member of the family could replace."""
    named = any(re.search(rf"(?<![A-Za-z])(?:{pattern})(?![A-Za-z])", sentence) for _noun, members in _FAMILIES.values() for pattern in members.values())
    return named


def claims_of(answer, support=""):
    """The sentences of an answer that make a claim: not a question, and with at least MIN_TERMS content terms, or at least MIN_QUANTITY_TERMS when the sentence counts something (a short quantitative claim is
    specific enough to check) or names a value (a member of a closed family such as an optimizer, or an activation: "The optimizer is RMSprop." is a claim); a short sentence naming nothing stays too vague to judge."""
    return [sentence for sentence in split_sentences(" ".join(str(answer).split())) if not sentence.rstrip().endswith("?")
            and (len(_terms(sentence)) >= MIN_TERMS or (len(_terms(sentence)) >= MIN_QUANTITY_TERMS and (quantity_phrases(sentence) or _SCIENTIFIC.search(sentence) or _names_a_value(sentence) or _states_a_ratio(sentence)
                                                                                    or _opposed_in(sentence, support))))]


_PREFIXES = ("un", "in", "im", "ir", "il", "non-", "non")


def _opposites(word):
    """The words that say the opposite of `word`: its ANTONYMS partners, the word without its negating prefix ("unstable": stable) and the word with one ("stable": unstable)."""
    found = {b if a == word else a for a, b in ANTONYMS if word in (a, b)}
    found.add(_prefix_opposites(word))
    found.update(prefix + word for prefix in _PREFIXES if _prefix_opposites(prefix + word) == word)
    return found - {""}


def _opposed_in(claim, support):
    """The content terms of `claim` whose opposite word occurs in `support`. A two-term sentence with such a term ("The policy is deterministic." against a passage saying
    "stochastic") is a claim the passages can contradict (24 Dec 2026: it was never assessed, so it was accepted); any other two-term sentence stays too vague to judge."""
    there = set(re.findall(r"[a-z][a-z-]*", support.lower()))
    return {term for word in set(re.findall(r"[a-z][a-z-]*", claim.lower())) if _opposites(word) & there for term in _terms(word)}


def _states_a_ratio(sentence):
    """Whether the sentence states a percentage or a multiple ("about 61%", "from 60% to 70%", "3x faster"): a short sentence that gives one is a claim the percentage rules can check (23 Dec 2026)."""
    return any(q[0] == "ratio" for q, _ in _quantities(sentence))


_IGNORED = frozenset({"ones", "one", "ones", "thing", "things", "something", "moving", "move", "moves"})  # stand-ins for a noun the sentence already named
_COMPARATOR = re.compile(r"\b(?:than|but|whereas|while|versus|rather)\b", re.IGNORECASE)
_QUANTITY = re.compile(r"\b(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|single|pair)\b", re.IGNORECASE)
_ALL_OF = re.compile(r"\ball\s+of\b", re.IGNORECASE)


_ONES = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split())}
_TENS = {"thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100, "thousand": 1000}
_NUMBER_WORDS = {**_ONES, **_TENS, "single": 1, "pair": 2, "dozen": 12}
_DENOMINATORS = {"half": 2, "halves": 2, "third": 3, "thirds": 3, "quarter": 4, "quarters": 4, "fourth": 4, "fourths": 4, "fifth": 5, "fifths": 5, "sixth": 6, "sixths": 6, "eighth": 8, "eighths": 8,
                 "tenth": 10, "tenths": 10, "twentieth": 20, "twentieths": 20, "fiftieth": 50, "hundredth": 100, "hundredths": 100}
_WORD = "|".join(sorted([*_NUMBER_WORDS, "a", "an"], key=len, reverse=True))
_FRACTION = re.compile(rf"\b(?:(?P<n>{_WORD})[\s-]+)?(?P<d>{'|'.join(sorted(_DENOMINATORS, key=len, reverse=True))})\b", re.IGNORECASE)
_SCALES = {"thousand": 1e3, "million": 1e6, "billion": 1e9, "trillion": 1e12}
_SUFFIXES = {"k": 1e3, "K": 1e3, "M": 1e6, "B": 1e9}  # 65M parameters, 4k tokens: a suffix glued to a number counts only before a lower-case noun (see _NUMBER), never in a name such as LLaMA-13B or 3B is.
# The pattern matches the letter case-insensitively (it shares the IGNORECASE flag); a lower-case m or b (metres, bits) is then not a scale and the number is skipped, as before.
_NAMED_BEFORE = re.compile(r"(?<![A-Za-z])(?!(?:The|A|An|These|Those|Its|Our|Their|Each|With|Only|About|Over|Nearly|Roughly)\b)[A-Z][A-Za-z0-9\-]*\s+$")  # Mistral 7B, LLaMA 65B: a size after a name is part of the name
_GLUE = "of on in for with and to at by is are was were a an the as from or over than".split()  # a word after 3B that makes it a label, not 3 billion of something


def _alternatives(words):
    return "|".join(sorted(words, key=len, reverse=True))


_UNIT_WORDS = rf"(?:(?:{_alternatives(['twenty', *(w for w, v in _TENS.items() if v < 100)])})(?:[\s-]+(?:{_alternatives([w for w, v in _ONES.items() if 1 <= v <= 9])}))?|{_alternatives(_ONES)})"
_HUNDREDS = rf"(?:{_UNIT_WORDS}\s+hundred(?:\s+{_UNIT_WORDS})?|(?:an?\s+)?hundred(?:\s+{_UNIT_WORDS})?|{_UNIT_WORDS})"
_SCALE = _alternatives(_SCALES)
_WORD_NUMBER = rf"(?:{_HUNDREDS}|an?(?=\s+(?:{_SCALE})\b))(?:\s+(?:{_SCALE})(?:\s+{_HUNDREDS})?)*|single|pair|dozen"  # two hundred thousand, twenty-five, one million two hundred thousand, a million
_DIGITS = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"  # 1,500,000 is one number; 8,16 is not 816
_NUMBER = re.compile(rf"(?<![A-Za-z0-9.\-])(?:(?P<d>{_DIGITS})(?:(?P<s>[KkMB])(?=\s+(?:in\s+total\b|in\s+all\b|overall\b)|\s+(?!(?:{_alternatives(_GLUE)})\b)[a-z])|\s+(?P<ds>{_SCALE})\b)?|(?P<w>{_WORD_NUMBER}))"
                     rf"(?![A-Za-z0-9]|\.\d)(?P<u>\s*(?:%|percent\b|per\s?cent\b|times\b|[x×](?![A-Za-z])|-?fold\b))?", re.IGNORECASE)


def number_value(text):
    """The value of the number `text` starts with: digits with thousands separators, a decimal with a scale word or suffix (1.5 million, 65M parameters, 4k tokens), or number words composed in English order
    (two hundred thousand, twenty-five, a million). None when it does not start with a number."""
    match = _NUMBER.match(" ".join(str(text).split()))
    return None if match is None else _value(match)


class Kilo(float):
    """A k-suffixed value (24 Dec 2026): "32k" is written for 32,000 and for 32,768 alike, so it stands for anything from n x 1000 to n x 1024 (see _interval and same_number)."""


def _value(match):
    if match.group("d") is not None:
        value = float(match.group("d").replace(",", ""))
        suffix, scale = match.group("s"), (match.group("ds") or "").lower()
        if suffix:
            if suffix not in _SUFFIXES or _NAMED_BEFORE.search(match.string[:match.start()]):
                return None
            value *= _SUFFIXES[suffix]
            if suffix in "kK" and not scale:
                return Kilo(value)
        if scale:
            value *= _SCALES[scale]
        return value
    words = [w for w in re.split(r"[\s-]+", match.group("w").lower()) if w]
    if words == ["dozen"] or words == ["single"] or words == ["pair"]:
        return float(_NUMBER_WORDS[words[0]])
    total = current = 0.0
    for word in words:
        if word in ("a", "an"):
            current = 1.0
        elif word == "hundred":
            current = (current or 1.0) * 100
        elif word in _SCALES:
            total += (current or 1.0) * _SCALES[word]
            current = 0.0
        else:
            current += _ONES.get(word, _TENS.get(word, 0))
    return total + current


def show_number(value):
    """A value as a reader writes it: 1500000 -> 1,500,000; 0.05 -> 0.05."""
    return f"{int(value):,}" if float(value).is_integer() else f"{value:,.6g}" if abs(value) < 1e6 else f"{value:,.0f}"
_LESS = re.compile(r"(?:fewer than|less than|under|below|smaller than|lower than)\s*(?:about\s+)?$", re.IGNORECASE)
_LESS_EQ = re.compile(r"(?:at most|no more than|up to|not more than|a maximum of)\s*$", re.IGNORECASE)
_MORE = re.compile(r"(?:more than|greater than|over|above|larger than|higher than|exceed(?:s|ing)?)\s*(?:about\s+)?$", re.IGNORECASE)
_MORE_EQ = re.compile(r"(?:at least|no fewer than|no less than|a minimum of)\s*$", re.IGNORECASE)
_OVER_SPAN = re.compile(r"\b(?:averag|repeat|run|ran|train|trained|evaluat|aggregat|report|spread|tuned|measur|comput|calculat|compar)\w*\s+(?:\w+\s+)?over\s*(?:about\s+)?$", re.IGNORECASE)  # "averaged over three seeds": over names the span of the repetition, it does not mean more than
_FUNCTION_WORDS = frozenset("of on in for with and to at by is are was were a an the as from or over than".split())
_APPROX = re.compile(r"(?:about|approximately|around|roughly|nearly|almost|some)\s*$", re.IGNORECASE)


_PHRASE_STOP = frozenset({*_FUNCTION_WORDS, "and", "or", "but", "which", "that", "each", "per", "be", "been", "has", "have", "had", "use", "uses", "used", "using", "while", "where", "when", "into", "across", "during",
                          "after", "before", "than", "can", "could", "may", "will", "would", "its", "their", "this", "these", "those", "it", "they", "we", "all", "both"})
_MAX_PHRASE = 3  # "8 key-value heads", "6 decoder layers", "64 A100 GPUs": the counted thing is a short noun phrase


def _norm_word(word):
    word = word.lower()
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def _phrase(text, start, end):
    """(head, modifiers) of the noun phrase a count at text[start:end] counts: the words after it up to a function word, punctuation or a verb form (at most _MAX_PHRASE), the last being the head
    ('8 key-value heads and 6 decoder layers': heads with key-value; layers with decoder). With no word after it the phrase is the one before ('a batch size of 512': size with batch). Words are lower-cased and
    a plural s dropped."""
    words: list[str] = []
    for token in re.finditer(r"[A-Za-z][A-Za-z0-9\-]*|\S", text[end:]):
        word = token.group(0)
        if not word[0].isalpha() or word.lower() in _PHRASE_STOP or (words and re.search(r"(?:ing|ed)$", word.lower())) or len(words) == _MAX_PHRASE:
            break
        words.append(_norm_word(word))
        if _norm_word(word) != word.lower():  # the first plural ends the phrase: '8 groups adds', '2 responses humans prefer'
            break
    if not words and re.search(r"(?<!\bout )\b(?:of|is|was|to|equals?|=)\s*(?:about\s+|approximately\s+)?$", text[:start], re.IGNORECASE) and not re.match(r"\s*of\b", text[end:]):
        earlier = [w for w in re.findall(r"[A-Za-z][A-Za-z\-]*", text[:start]) if w.lower() not in _FUNCTION_WORDS]  # 'a batch size of 512': the phrase before the number
        words = [_norm_word(w) for w in earlier[-2:]]
    if not words:
        return "", ()
    return words[-1], tuple(words[:-1])


def quantity_phrases(sentence):
    """[(value, relation, head, modifiers)] for the counts a sentence states, each bound to the noun phrase it counts (see `_phrase`). A count written 'one' is left out: it is mostly a pronoun or an article, not a quantity."""
    return [phrase for _, phrase in _phrase_spans(sentence)]


# "the top-2 experts" (24 Dec 2026): the number after "top-" counts the noun that follows, unless that noun is a metric ("top-1 accuracy" is a measure, not one accuracy)
_TOP_N = re.compile(r"\b(top)-(?=\d+\s+(?!(?:accuracy|error|errors|score|scores|precision|recall|performance|rate|rates)\b)[a-z])", re.IGNORECASE)


def _phrase_spans(sentence):
    """quantity_phrases with the (start, end) of each number in the whitespace-normalised sentence."""
    text, found = _TOP_N.sub(r"\1 ", " ".join(str(sentence).split())), []  # "top-2 experts" counts 2 experts, like "top 2 experts" (same length, so the spans still fit the sentence)
    for match in _NUMBER.finditer(text):
        value = _value(match)
        if value is None or (value == 1 and match.group(0).lower() == "one") or (match.group("u") or "").strip():
            continue
        raw = match.group("d") or ""
        if raw.isdigit() and len(raw) == 4 and 1900 <= value <= 2100:
            continue
        head, modifiers = _phrase(text, match.start(), match.end())
        if not head:  # "2 of the 8 experts": the part counts what the whole counts (19 Dec 2026)
            whole = re.match(r"\s+(?:out\s+)?of\s+(?:the\s+|these\s+|those\s+)?", text[match.end():], re.IGNORECASE)
            following = _NUMBER.match(text, match.end() + whole.end()) if whole else None
            value_of_whole = _value(following) if following else None
            if following and value_of_whole is not None and value_of_whole > value:
                head, modifiers = _phrase(text, following.start(), following.end())
        if head:
            before = text[:match.start()]
            rel = next((name for pattern, name in ((_LESS_EQ, "le"), (_MORE_EQ, "ge"), (_LESS, "lt"), (_MORE, "gt")) if pattern.search(before)), "eq")
            found.append((match.span(), (value, rel, head, modifiers)))
    return found


def _same_word(a, b):
    return a == b or (len(a) >= PREFIX and len(b) >= PREFIX and a[:PREFIX] == b[:PREFIX])


def _unit_seconds(head):
    word = head.lower().rstrip("s") if head.lower() not in _DURATION_UNITS else head.lower()
    return _DURATION_UNITS.get(word)


def _duration_backed(value, rel, head, modifiers, stated):
    """True when the claim's duration is the same span as a stated one written in another unit ('3 days' backed by '72 hours', 'two weeks' by '14 days'): both are compared in seconds (21 Dec 2026)."""
    unit = _unit_seconds(head)
    if unit is None or modifiers:
        return False
    claimed = (value * unit, rel, False)
    return any(compare_quantities(claimed, (p[0] * other, p[1])) == "supports" for p in stated if not p[3] and (other := _unit_seconds(p[2])) is not None)


def _between_ranges(sentence):
    """[(low, high, head, modifiers)] for each "between A and B" a sentence states of a counted thing (26 Dec 2026): "a batch size between 32 and 128" bounds the batch size to [32, 128].
    Both ends must be numbers, so "between the encoder and decoder" is no range."""
    text, found = " ".join(str(sentence).split()), []
    for match in re.finditer(r"\bbetween\s+", text, re.IGNORECASE):
        low = _NUMBER.match(text, match.end())
        joint = re.match(r"\s+and\s+", text[low.end():], re.IGNORECASE) if low else None
        high = _NUMBER.match(text, low.end() + joint.end()) if low and joint else None
        if low is None or high is None:
            continue
        a, b = _value(low), _value(high)
        if a is None or b is None or a >= b or (low.group("u") or "").strip() or (high.group("u") or "").strip():
            continue
        head, modifiers = _phrase(text, high.start(), high.end())  # "between 32 and 128 tokens"
        if not head:  # "a batch size between 32 and 128": read as "a batch size of 32"
            written = low.group(0)
            head, modifiers = _phrase(text[:match.start()] + "of " + written + text[high.end():], match.start() + 3, match.start() + 3 + len(written))
        if head:
            found.append((a, b, head, modifiers))
    return found


_STATED_SPAN = re.compile(r"\b(?:(?P<between>between)|(?P<from>(?:(?:ranges?|ranging|varies|vary|varying)\s+)?from))\s+", re.IGNORECASE)
_SPAN_BOUND = re.compile(r"\b(?P<rel>more\s+than|greater\s+than|over|above|at\s+least|fewer\s+than|less\s+than|under|below|at\s+most|up\s+to)\s+(?=\d)", re.IGNORECASE)
_SCI = r"\d+(?:\.\d+)?(?:[eE][-+]?\d+|\s*[x×]\s*10\^?[-−]?\d+)"
_SCIENTIFIC_SPAN = re.compile(rf"\b(?:between|from)\s+(?P<low>{_SCI})\s+(?:and|to)\s+(?P<high>{_SCI})(?!\w|\.\d)|(?<![\w.])(?P<point>{_SCI})(?!\w|\.\d)")


def _sci_value(text):
    """The value of "5e-5" or "3 x 10^-4"."""
    mantissa, exponent = re.split(r"\s*(?:[eE]|[x×]\s*10\^?)\s*", text.replace("−", "-"), maxsplit=1)
    return float(mantissa) * 10 ** float(exponent)


_DASHED_SPAN = re.compile(r"(?<![\w.\-–])(?P<low>\d+(?:\.\d+)?)\s*[-–]\s*(?P<high>\d+(?:\.\d+)?)(?!\w|\.\d|\s*[-–]\s*\d)")
_NOT_A_SPAN = re.compile(r"\b(?:pages?|pp\.?|p\.|equations?|eqs?\.?|sections?|§|tables?|figures?|figs?\.?|lines?|chapters?|appendix|steps?|rows?|columns?|layers?\s+\d+\s*$)\s*\(?$", re.IGNORECASE)
_SPAN_RELATIONS = {"more than": "gt", "greater than": "gt", "over": "gt", "above": "gt", "at least": "ge", "fewer than": "lt", "less than": "lt", "under": "lt", "below": "lt", "at most": "le", "up to": "le"}
_SPAN_LEAD = re.compile(r"\s+(?:is|are|was|were|lies|lie|ranges?|varies|vary)\s*$|\s+(?:ranging|varying)\s*$", re.IGNORECASE)


def _span_phrase(text, start, end, high_start, high_end):
    """(head, modifiers) of what a stated span or bound counts: the noun after its last number ("between 4 and 16 experts"), else the noun phrase before it ("the batch size is between")."""
    head, modifiers = _phrase(text, high_start, high_end) if re.match(r"\s*[A-Za-z]", text[high_end:]) else ("", ())
    if head:
        return head, modifiers
    lead = _SPAN_LEAD.sub(" is", text[:start].rstrip()) + " "
    lead = lead if re.search(r"\b(?:is|of)\s*$", lead) else lead.rstrip() + " of "
    return _phrase(lead + "1", len(lead), len(lead) + 1)


def _stated_spans(sentence):
    """[(interval, head, modifiers, is a span)] for each number a sentence gives of a counted thing (27 Dec 2026): "between A and B", "from A to B" and "ranges from A to B" are the
    interval [A, B]; "more than N", "at most N" and the like are open intervals; a bare N is the point [N, N]. "between the encoder and decoder" names no numbers and is no span."""
    text, found, used = " ".join(str(sentence).split()), [], []
    for match in _STATED_SPAN.finditer(text):
        low = _NUMBER.match(text, match.end())
        joint = re.match(r"\s+(?:and|to)\s+" if match.group("between") else r"\s+to\s+", text[low.end():], re.IGNORECASE) if low else None
        high = _NUMBER.match(text, low.end() + joint.end()) if low and joint else None
        if low is None or high is None:
            continue
        a, b = _value(low), _value(high)
        if a is None or b is None or a >= b or (low.group("u") or "").strip() or (high.group("u") or "").strip():
            continue
        head, modifiers = _span_phrase(text, match.start(), match.end(), high.start(), high.end())
        if head:
            found.append(((a, True, b, True), head, modifiers, True))
        used.append((match.start(), high.end()))
    for match in _SCIENTIFIC_SPAN.finditer(text):  # "between 1e-5 and 1e-4", "a learning rate of 5e-5" (28 Dec 2026)
        low_text, high_text = match.group("low") or match.group("point"), match.group("high")
        a_value, b_value = _sci_value(low_text), _sci_value(high_text) if high_text else _sci_value(low_text)
        if any(a <= match.start() < b for a, b in used) or a_value > b_value:
            continue
        head, modifiers = _span_phrase(text, match.start(), match.end(), match.end(), match.end())
        if head:
            found.append(((a_value, True, b_value, True), head, modifiers, bool(high_text)))
        used.append((match.start(), match.end()))
    for match in _DASHED_SPAN.finditer(text):  # "a batch size of 32-128", "32–128 tokens": not pages, equations, sections or years (28 Dec 2026)
        a_value, b_value = float(match.group("low")), float(match.group("high"))
        if any(a <= match.start() < b for a, b in used) or a_value >= b_value or _NOT_A_SPAN.search(text[:match.start()]) or (a_value.is_integer() and 1800 <= a_value <= 2100 and 1800 <= b_value <= 2100):
            continue
        head, modifiers = _span_phrase(text, match.start(), match.start(), match.start("high"), match.end())
        if head:
            found.append(((a_value, True, b_value, True), head, modifiers, True))
        used.append((match.start(), match.end()))
    for match in _SPAN_BOUND.finditer(text):
        number = _NUMBER.match(text, match.end())
        value = _value(number) if number else None
        if number is None or value is None or any(a <= match.start() < b for a, b in used):
            continue
        head, modifiers = _span_phrase(text, match.start(), match.end(), number.start(), number.end())
        if head:
            found.append((_interval(value, _SPAN_RELATIONS[" ".join(match.group("rel").lower().split())]), head, modifiers, False))
        used.append((match.start(), number.end()))
    for number in _NUMBER.finditer(text):
        value = _value(number)
        if value is None or not number.group("d") or any(a <= number.start() < b for a, b in used):
            continue
        head, modifiers = _span_phrase(text, number.start(), number.start(), number.start(), number.end())
        if head:
            found.append(((value, True, value, True), head, modifiers, False))
    return found


def _span_verdict(claim, sentences):
    """(verdict, reason) for a claim that states a span ("between 32 and 128", "from 32 to 128"), or a bound against a span the passages state, compared with the passages' span, bound or
    value of the same counted thing (27 Dec 2026): what the passages allow lying inside the claim's span supports it, nothing in common contradicts it, a partial overlap is insufficient
    evidence. None when the claim states no span, no bound against a span, or the passages give nothing of that thing."""
    mine = _stated_spans(claim)
    theirs = [span for sentence in sentences for span in _stated_spans(sentence)]
    for interval, head, modifiers, is_span in mine:
        unit = _unit_seconds(head)
        if unit is not None:  # "between 2 and 4 hours" against "150 minutes": durations are compared in seconds (28 Dec 2026)
            interval = (interval[0] * unit, interval[1], interval[2] * unit, interval[3])
            theirs = [((t[0][0] * other, t[0][1], t[0][2] * other, t[0][3]), head, t[2], t[3]) if (other := _unit_seconds(t[1])) is not None else t for t in theirs]
        same = [t for t in theirs if _same_word(t[1], head) and all(any(_same_word(m, n) for n in t[2]) for m in modifiers)]
        if not same or not (is_span or (interval[0] != interval[2] and any(t[3] for t in same))):
            continue
        thing = " ".join([*modifiers, head])
        if any(_within(t[0], interval) for t in same):
            return SUPPORTED, f"the passages' {thing} lies within the claim's"
        if all(_apart(t[0], interval) for t in same):
            return CONTRADICTED, f"the claim's {thing} has no value in common with the passages'"
        return INSUFFICIENT, f"the passages' {thing} only partly overlaps the claim's"
    return None


_TABLE_ROW_SENTENCE = re.compile(r"^Table\s+(?P<table>\S+)\s+\((?P<caption>.*)\)\s+row\s+(?P<label>[^:]+):\s+(?P<cells>.+?)\.?$")
_TABLE_CELL = re.compile(r"^(?P<header>[^:(]+?)(?:\s+\((?P<subs>[^)]*)\))?:\s+(?P<values>.+)$")
_CELL_CLAIM = re.compile(r"^(?P<subject>.+?)\s+(?:(?:scores?|scored|reach(?:es|ed)?|achieve[sd]?|obtain(?:s|ed)?|gets?|got)\s+(?:an?\s+)?(?:score\s+of\s+)?|(?:has|have|had)\s+an?\s+score\s+of\s+)(?:(?P<bound>about|around|roughly|approximately|nearly|almost|over|above|more\s+than|at\s+least|under|below|less\s+than|at\s+most)\s+)?(?P<value>\d+(?:\.\d+)?)\s*%?"
                         r"\s+(?:on|in)\s+(?:the\s+)?(?P<header>[A-Za-z0-9][\w.-]*(?:\s+[A-Z0-9][\w.-]*)?)(?P<rest>.*?)\.?$")


_CELL_CLAIM_ORDERS = (re.compile(r"^(?P<subject>.+?)['’]s\s+(?P<header>[A-Za-z0-9][\w.-]*(?:\s+[A-Z0-9][\w.-]*)?)\s+(?:score|accuracy|result)\s+(?:is|was|of)\s+(?:(?P<bound>about|around|roughly|approximately|nearly|almost|over|above|more\s+than|at\s+least|under|below|less\s+than|at\s+most)\s+)?(?P<value>\d+(?:\.\d+)?)\s*%?(?P<rest>.*?)\.?$"),
                      re.compile(r"^On\s+(?:the\s+)?(?P<header>[A-Za-z0-9][\w.-]*(?:\s+[A-Z0-9][\w.-]*)?)\s*,\s*(?P<subject>.+?)\s+(?:scores?|scored|reach(?:es|ed)?|achieve[sd]?|obtain(?:s|ed)?|gets?|got)\s+(?:(?P<bound>about|around|roughly|approximately|nearly|almost|over|above|more\s+than|at\s+least|under|below|less\s+than|at\s+most)\s+)?(?P<value>\d+(?:\.\d+)?)\s*%?(?P<rest>.*?)\.?$", re.IGNORECASE))


def _cell_conditions(text):
    """`text` with the prompting conditions spelled as a table's sub-columns spell them: "chain-of-thought" and "chain of thought" are "cot", "standard prompting" is "standard", an
    external calculator is "ext calc" (28 Dec 2026, 29 Dec 2026)."""
    text = re.sub(r"(?:\+\s*)?\b(?:(?:an?\s+)?external\s+calculator|ext\.?\s*calc\.?)(?!\w)", "ext calc", text)
    return re.sub(r"\bstandard\s+prompting\b", "standard", re.sub(r"chain[\s-]+of[\s-]+thought", "cot", text))


_CONDITION_ROW = re.compile(r"^(?P<base>.+?)\s*\((?P<tag>standard|chain[\s-]+of[\s-]+thought|cot|\+?\s*ext\.?\s*calc\.?|external\s+calculator)\)$", re.IGNORECASE)


def _condition_rows(rows):
    """`rows` with the prompting-condition rows of one table folded into one row per model (29 Dec 2026): "GPT-3 175B (standard)", "GPT-3 175B (chain of thought)" and "GPT-3 175B
    (+ ext. calc)" of Table 1 become the row "GPT-3 175B" whose cells hold one value per condition, like a paired cell, so a claim naming the model and a condition is checked against the
    row of that condition and one naming none against every value. Any other parenthesised label ("HellaSwag (10-shot)") is left as it is."""
    out: list = []
    folded: dict = {}
    for table, label, cells in rows:
        found = _CONDITION_ROW.match(label)
        if not found:
            out.append((table, label, cells))
            continue
        condition = _cell_conditions(found.group("tag").lower()).strip()
        key = (table, found.group("base").strip().lower())
        if key not in folded:
            folded[key] = (table, found.group("base").strip(), {})
            out.append(folded[key])
        for header, values in cells.items():
            if len(values) == 1:
                folded[key][2].setdefault(header, []).append((condition, values[0][1]))
    return out


def _table_rows(sentences):
    """[(table, row label, {header: [(condition, value)]})] of the table-row sentences evidence.table_row_passages writes ("Table 2 (caption) row Mixtral 8x7B: MMLU: 70.6%; ..."): a
    paired cell ("GSM8K (standard / CoT): 17.9 56.9") keeps each value with its condition; a cell whose values do not match its conditions one for one keeps them with no condition."""
    rows = []
    for sentence in sentences:
        match = _TABLE_ROW_SENTENCE.match(" ".join(str(sentence).split()))
        if not match:
            continue
        cells: dict[str, list] = {}
        for cell in match.group("cells").split("; "):
            parsed = _TABLE_CELL.match(cell.strip())
            if not parsed:
                continue
            values = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", re.sub(r"\(\s*[+-]\s*\d[\d.]*\s*\)", "", parsed.group("values")))]  # "46.9 (+31.3)": the gain is not a value of the cell
            subs = [sub.strip().lower() for sub in (parsed.group("subs") or "").split("/") if sub.strip()]
            cells[parsed.group("header").strip().lower()] = list(zip(subs, values)) if subs and len(subs) == len(values) else [("", v) for v in values]
        rows.append((match.group("table"), match.group("label").strip(), cells))
    return _condition_rows(rows)


def _is_proportion(written, after=""):
    """Whether a number as written is a proportion ("0.706"): a decimal below one with no percent sign after it."""
    return bool(re.fullmatch(r"0?\.\d+", written)) and not after.lstrip().startswith(("%", "percent", "per cent"))


def _percent_named(value, sentences):
    """`value` x 100 when the sentences state that figure as a percentage ("0.706" and "70.6%" are one figure), else `value` (25 Dec 2026). Only a percentage the passages print is
    matched, so a count or a plain score is never scaled."""
    scaled = round(value * 100, 10)
    return scaled if any(re.search(rf"(?<![\d.]){re.escape(show_number(scaled))}\s*(?:%|percent\b|per\s?cent\b)", str(s)) for s in sentences) else value


_APPROXIMATE_BOUNDS = ("about", "around", "roughly", "approximately", "nearly", "almost")


def _bound_holds(bound, claimed, stated, decimals):
    """Whether a cell's `stated` value is what "<bound> <claimed>" says: an approximation holds within half a unit of the claim's last digit or 1% of it, whichever is wider;
    "over" / "above" / "more than" need a larger value, "at least" an equal or larger one, "under" / "below" / "less than" a smaller one, "at most" an equal or smaller one."""
    if bound in _APPROXIMATE_BOUNDS:
        return abs(stated - claimed) <= max(0.5 * 10 ** -decimals, 0.01 * abs(claimed)) + 1e-9
    return {"over": stated > claimed, "above": stated > claimed, "more than": stated > claimed, "at least": stated >= claimed,
            "under": stated < claimed, "below": stated < claimed, "less than": stated < claimed, "at most": stated <= claimed}.get(bound, False)


def _versioned_row(subject, label, rows, sentences):
    """True when `subject` names the row label's unversioned family with a version and the label's size ("gpt-3 175b" for "GPT 175B"), the passages name that version outside the
    table rows ("GPT-3"), and no row has the versioned name. Without that evidence the mapping is uncertain and nothing is matched."""
    words = label.lower().split()
    if len(words) != 2 or not re.fullmatch(r"[a-z]+", words[0]) or not re.fullmatch(r"(?:\d+x)?\d+(?:\.\d+)?[bmkt]", words[1]):
        return False
    hit = re.search(rf"(?<![\w-]){re.escape(words[0])}-?(\d+(?:\.\d+)?)\s+{re.escape(words[1])}(?![\w.])", subject)
    if not hit or any(re.match(rf"{re.escape(words[0])}-?{re.escape(hit.group(1))}\s", other[1].lower()) for other in rows):
        return False
    return any(not _TABLE_ROW_SENTENCE.match(" ".join(str(s).split())) and re.search(rf"(?<![\w-]){re.escape(words[0])}-?{re.escape(hit.group(1))}(?![\w.])", str(s), re.IGNORECASE)
               for s in sentences)


def _table_cell_verdict(claim, sentences):
    """(verdict, reason) for "X scores V on H" against the table-row sentences of the passages (27 Dec 2026): the row named X and the column H decide. The cell's value supports the
    claim and another value contradicts it; a row with no column H, a model no row names, or a paired cell the claim names no condition of is insufficient evidence. None when the
    claim is not of that form or the passages hold no table row."""
    rows = _table_rows(sentences)
    text = " ".join(str(claim).split()).rstrip(".")
    match = _CELL_CLAIM.match(text) or next((m for m in (order.match(text) for order in _CELL_CLAIM_ORDERS) if m), None)  # "X's MMLU score is V", "On MMLU, X scores V" (28 Dec 2026)
    if not rows or not match:
        return None
    subject, header, value, rest = match.group("subject").lower(), match.group("header").lower(), float(match.group("value")), _cell_conditions(match.group("rest").lower())
    if _is_proportion(match.group("value"), text[match.end("value"):]):  # "0.706 on MMLU" against a "70.6%" cell: one figure written two ways (25 Dec 2026)
        value = _percent_named(value, sentences)
    named = [row for row in rows if re.search(rf"(?<![\w.]){re.escape(row[1].lower())}(?![\w.])", subject)]
    if not named:  # "GPT-3 175B" for the row "GPT 175B", when the passages name GPT-3 themselves and no row is "GPT-3 175B" (25 Dec 2026)
        named = [row for row in rows if _versioned_row(subject, row[1], rows, sentences)]
    if not named:  # a table given the other way round, a benchmark per row and a model per column (Mixtral's Table 3) (28 Dec 2026)
        turned = [(row[0], column, {header: values}) for row in rows if re.sub(r"\s*\([^)]*\)", "", row[1]).strip().lower() == header
                  for column, values in row[2].items() if re.search(rf"(?<![\w.]){re.escape(column)}(?![\w.])", subject)]
        named = turned
    if not named:
        return INSUFFICIENT, f"no table row in the passages is the {match.group('subject')!r} row"
    cells = [(row, row[2][header]) for row in named if header in row[2]]
    if not cells:
        return INSUFFICIENT, f"the {named[0][1]} row of Table {named[0][0]} has no {match.group('header')} column"
    row, values = cells[0]
    conditions = [v for v in values if v[0] and re.search(rf"(?<!\w){re.escape(v[0])}(?!\w)", rest)]
    if len(values) > 1 and len(conditions) > 1:
        return (INSUFFICIENT, f"the {row[1]} row of Table {row[0]} gives {len(values)} {match.group('header')} values and the claim names more than one of their conditions")
    bound = " ".join((match.group("bound") or "").lower().split())
    if bound:  # "about 71%", "over 70%", "under 70%" against the cell (25 Dec 2026)
        decimals = len(match.group("value").split(".")[1]) if "." in match.group("value") else 0
        held = lambda stated: _bound_holds(bound, value, stated, decimals)  # noqa: E731
        chosen = conditions if len(conditions) == 1 else values
        if len(conditions) > 1:
            return (INSUFFICIENT, f"the {row[1]} row of Table {row[0]} gives {len(values)} {match.group('header')} values and the claim names more than one of their conditions")
        listed = ", ".join(f"{show_number(v)}{f' ({c})' if c else ''}" for c, v in chosen)
        if all(held(v) for _, v in chosen):
            return SUPPORTED, f"Table {row[0]}, row {row[1]}, column {match.group('header')}: {listed} is {bound} {show_number(value)}"
        if not any(held(v) for _, v in chosen):
            return CONTRADICTED, f"Table {row[0]} gives the {row[1]} row {listed} for {match.group('header')}, which is not {bound} {show_number(value)}"
        return INSUFFICIENT, f"the {row[1]} row of Table {row[0]} gives {listed} for {match.group('header')}, and the claim does not say which is {bound} {show_number(value)}"
    if len(values) > 1 and not conditions:  # "PaLM 540B scores 56.9 on GSM8K" against "17.9 56.9" under "standard / CoT": a value of the cell, under the condition it has (25 Dec 2026)
        listed = ", ".join(f"{show_number(v)}{f' ({c})' if c else ''}" for c, v in values)
        hits = [(c, v) for c, v in values if abs(v - value) < 1e-9]
        if hits:
            under = " or ".join(sorted({c for c, _ in hits if c}))
            return SUPPORTED, f"Table {row[0]}, row {row[1]}, column {match.group('header')}{f' ({under})' if under else ''}; the claim names no condition"
        return CONTRADICTED, f"Table {row[0]} gives the {row[1]} row {listed} for {match.group('header')}, not {show_number(value)}"
    stated = (conditions or values)[0][1]
    if abs(stated - value) < 1e-9:
        return SUPPORTED, f"Table {row[0]}, row {row[1]}, column {match.group('header')}"
    return CONTRADICTED, f"Table {row[0]} gives the {row[1]} row {show_number(stated)} for {match.group('header')}, not {show_number(value)}"


_UP_VERBS = r"improves?|improved|increases?|increased|rises|rose|raises?|raised|boosts?|boosted|helps?|helped|lifts?|lifted"
_DOWN_VERBS = r"hurts?|harms?|harmed|lowers?|lowered|reduces?|reduced|drops?|dropped|decreases?|decreased|falls?|fell|declines?|declined"
_NUM = r"\d+(?:\.\d+)?"
_HEADER = r"[A-Za-z0-9][\w.-]*(?:\s+[A-Z0-9][\w.-]*)?"
_CHANGE_FROM_TO = (re.compile(rf"^(?P<subject>.+?)\s+(?P<verb>{_UP_VERBS}|{_DOWN_VERBS}|goes|went)\s+from\s+(?P<a>{_NUM})\s*%?\s+to\s+(?P<b>{_NUM})\s*%?\s+(?:on|in)\s+(?:the\s+)?(?P<header>{_HEADER})(?P<rest>.*)$"),
                   re.compile(rf"^(?P<subject>.+?)\s+(?P<verb>{_UP_VERBS}|{_DOWN_VERBS}|goes|went)\s+(?:on|in)\s+(?:the\s+)?(?P<header>{_HEADER})\s+from\s+(?P<a>{_NUM})\s*%?\s+to\s+(?P<b>{_NUM})\s*%?(?P<rest>.*)$"))
_CONDITION_EFFECT = re.compile(rf"^(?P<condition>.+?)\s+(?P<verb>{_UP_VERBS}|{_DOWN_VERBS})\s+(?P<subject>.+?)\s+(?:on|in)\s+(?:the\s+)?(?P<header>{_HEADER})"
                               rf"(?:\s+by\s+(?P<delta>{_NUM})\s*(?:percentage\s+points?|points?|%)?)?(?P<rest>.*)$")


def _table_change_verdict(claim, sentences):
    """(verdict, reason) for a claimed change between the paired conditions of one table cell (25 Dec 2026): "PaLM 540B improves from 17.9 to 56.9 on GSM8K with CoT" and
    "Chain-of-thought prompting hurts PaLM 540B on GSM8K" against "GSM8K (standard / CoT): 17.9 56.9". The row the claim names and its column decide: the stated figures must be
    two of the cell's values under different conditions (the later one under the condition the claim names, if it names one), and the change must go the way the verb says.
    A row with one value per cell cannot show a change. None when the claim is not of that form, or no table row is in the passages."""
    rows = _table_rows(sentences)
    text = re.sub(r"(?i)\bstandard\s+prompting\b", "standard", re.sub(r"(?i)chain[\s-]+of[\s-]+thought", "cot", " ".join(str(claim).split()).rstrip(".")))
    text = re.sub(r"(?i)\bCoT\b", "cot", text)
    found = next((m for m in (pattern.match(text) for pattern in (*_CHANGE_FROM_TO, _CONDITION_EFFECT)) if m), None)
    if not rows or not found:
        return None
    groups = found.groupdict()
    subject, header, rest = groups["subject"].lower(), groups["header"].lower(), (groups.get("rest") or "").lower()
    condition_words = (groups.get("condition") or "").lower()
    if groups.get("condition") is not None and not re.search(r"\b(?:cot|standard)\b", condition_words):
        return None  # "Data quality improves the model on MMLU": not a prompting condition of a table
    named = [row for row in rows if re.search(rf"(?<![\w.]){re.escape(row[1].lower())}(?![\w.])", subject)]
    cells = [(row, row[2][header]) for row in named if header in row[2]]
    if not named:
        return INSUFFICIENT, f"no table row in the passages is the {groups['subject']!r} row"
    if not cells:
        return INSUFFICIENT, f"the {named[0][1]} row of Table {named[0][0]} has no {groups['header']} column"
    row, values = cells[0]
    paired = [(c, v) for c, v in values if c]
    if len(paired) < 2:
        return INSUFFICIENT, f"the {row[1]} row of Table {row[0]} gives one {groups['header']} value, so it shows no change between conditions"
    listed = ", ".join(f"{show_number(v)} ({c})" for c, v in paired)
    up = bool(re.fullmatch(_UP_VERBS, groups["verb"].lower())) if groups["verb"].lower() not in ("goes", "went") else None
    target = next((c for c, _ in paired if re.search(rf"\b{re.escape(c)}\b", condition_words or rest)), None)
    if groups.get("a") is not None:
        a, b = float(groups["a"]), float(groups["b"])
        before = [c for c, v in paired if abs(v - a) < 1e-9]
        after = [c for c, v in paired if abs(v - b) < 1e-9 and (target is None or c == target)]
        if not before or not after or set(before) == set(after):
            return CONTRADICTED, f"Table {row[0]} gives the {row[1]} row {listed} for {groups['header']}, not a change from {show_number(a)} to {show_number(b)}"
        if up is not None and (b > a) != up:
            return CONTRADICTED, f"Table {row[0]}: {show_number(a)} to {show_number(b)} for {groups['header']} is not the change the claim's verb says"
        return SUPPORTED, f"Table {row[0]}, row {row[1]}, column {groups['header']}: {listed}"
    if target is None:
        return INSUFFICIENT, f"the {row[1]} row of Table {row[0]} has no {condition_words} value for {groups['header']}"
    others = [(c, v) for c, v in paired if c != target]
    baseline = next(((c, v) for c, v in others if c == "standard"), others[0] if len(others) == 1 else None)
    if baseline is None:
        return INSUFFICIENT, f"the {row[1]} row of Table {row[0]} gives {listed} for {groups['header']}, and the claim does not say what the change is measured from"
    value = dict(paired)[target]
    if abs(value - baseline[1]) < 1e-9 or (value > baseline[1]) != up:
        return CONTRADICTED, f"Table {row[0]} gives the {row[1]} row {listed} for {groups['header']}: {target} does not {groups['verb'].lower().rstrip('s')} it"
    if groups.get("delta") and abs(abs(value - baseline[1]) - float(groups["delta"])) > 0.05 + 1e-9:
        return CONTRADICTED, f"Table {row[0]} gives the {row[1]} row {listed} for {groups['header']}: a change of {show_number(round(abs(value - baseline[1]), 6))}, not {groups['delta']}"
    return SUPPORTED, f"Table {row[0]}, row {row[1]}, column {groups['header']}: {listed}"


def _range_binding(claim, sentences):
    """(verdict, reason) for a claimed count of a thing the passages bound with "between A and B": contradicted outside the range, insufficient_evidence inside it (the boundaries included), since a range
    does not pin one value; None when no range of that thing is stated (26 Dec 2026)."""
    ranges = [r for sentence in sentences for r in _between_ranges(sentence)]
    if not ranges:
        return None
    for value, rel, head, modifiers in quantity_phrases(claim):
        mine = [r for r in ranges if _same_word(r[2], head) and all(any(_same_word(m, n) for n in r[3]) for m in modifiers) and len(r[3]) == len(modifiers)]
        if not mine:
            continue
        thing = " ".join([*modifiers, head])
        span = ", ".join(f"between {show_number(low)} and {show_number(high)}" for low, high, _, _ in mine)
        claimed = (value, rel, False)
        if all(compare_quantities(claimed, (low, "ge")) == "contradicts" or compare_quantities(claimed, (high, "le")) == "contradicts" for low, high, _, _ in mine):
            return CONTRADICTED, f"the claim says {_said(value, rel)} {thing} where the passages state {span}"
        return INSUFFICIENT, f"the passages state {thing} {span}, which neither confirms nor rules out {_said(value, rel)}"
    return None


def quantity_binding(claim, sentences):
    """(verdict, reason) when a count the claim states is not backed by the same counted thing in the cited sentences, else None. A count is backed only by a stated count of the same head noun whose modifiers
    include the claim's ('8 heads' is backed by '8 key-value heads'); a number that occurs in the passage for another noun ('6 decoder layers' for '6 heads') backs nothing.
    * contradicted: the passages state that exact phrase with a value the claim's does not match;
    * insufficient_evidence: the passages count no such thing, count it only with other modifiers (6 heads against 8 key-value heads: the query heads are not stated), or give the number for something else."""
    ranged = _range_binding(claim, sentences)
    if ranged:
        return ranged
    stated = [phrase for sentence in sentences for phrase in quantity_phrases(sentence)]
    proportions = {_value(m) for m in _NUMBER.finditer(str(claim)) if _value(m) is not None and _is_proportion(m.group(0).strip(), str(claim)[m.end():])}
    for value, rel, head, modifiers in quantity_phrases(claim):
        if value in proportions and _percent_named(value, sentences) != value:  # "an accuracy of 0.706" against "an accuracy of 70.6%" (25 Dec 2026)
            continue
        if value in proportions:  # "an accuracy of 0.71" against "an accuracy of 70.6%": the passage's percentage of the same thing is another figure
            given = [float(m.group(1)) for sentence in sentences if any(_same_word(w, head) for w in re.findall(r"[A-Za-z][\w-]*", str(sentence)))
                     for m in re.finditer(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(?:%|percent\b|per\s?cent\b)", str(sentence))]
            if given and rel == "eq":
                return CONTRADICTED, f"the claim gives {head} as {show_number(value)} ({show_number(round(value * 100, 10))}%) where the passages state {', '.join(show_number(g) + '%' for g in given)}"
        claimed = (value, rel, False)
        peers = [p for p in stated if _same_word(p[2], head)]
        compatible = [p for p in peers if all(any(_same_word(m, n) for n in p[3]) for m in modifiers)]
        if any(compare_quantities(claimed, p) == "supports" for p in compatible):
            continue
        if _duration_backed(value, rel, head, modifiers, stated):
            continue
        thing = " ".join([*modifiers, head])
        exact = [p for p in compatible if len(p[3]) == len(modifiers)]
        if exact and all(compare_quantities(claimed, p) == "contradicts" for p in exact):
            return CONTRADICTED, f"the claim says {_said(value, rel)} {thing} where the passages state {', '.join(_said(p[0], p[1]) for p in exact)}"
        if exact:
            return INSUFFICIENT, f"the passages state {', '.join(_said(p[0], p[1]) for p in exact)} {thing}, which neither confirms nor rules out {_said(value, rel)}"
        elsewhere = [p for p in stated if p not in compatible and compare_quantities(claimed, p) == "supports"]
        if elsewhere:
            other = elsewhere[0]
            return INSUFFICIENT, f"the passages give {show_number(value)} for {' '.join([*other[3], other[2]])}, not for {thing}"
        if peers:
            return INSUFFICIENT, f"the passages count {thing} only as {', '.join(' '.join([*p[3], p[2]]) for p in peers)}"
        return INSUFFICIENT, f"the passages state no number of {thing}"
    return None


def quantities(sentence):
    """See `_quantities`: the quantities alone."""
    return [quantity for quantity, _ in _quantities(sentence)]


def _quantities(sentence):
    """[((kind, value, relation, approximate, noun)] written)] for the numbers a sentence states (`written` is the number as the text writes it). kind is `count` (a plain number or number word, noun = the word after it) or `ratio` (a percentage, a fraction such as one half, or `N times`, all as plain numbers: 5% is 0.05, five times is 5).
    relation is eq, lt, le, gt or ge from the words before it. A number glued to letters or hyphens (GQA-8, T5, 13B) or that looks like a year names something, it is not a quantity."""
    text, found, taken = " ".join(str(sentence).split()), [], []

    def relation(before):
        if _OVER_SPAN.search(before):
            return "eq"
        for pattern, name in ((_LESS_EQ, "le"), (_MORE_EQ, "ge"), (_LESS, "lt"), (_MORE, "gt")):
            if pattern.search(before):
                return name
        return "eq"
    for match in _FRACTION.finditer(text):
        numerator = (match.group("n") or "one").lower()
        top = 1 if numerator in ("a", "an") else _NUMBER_WORDS.get(numerator)
        if top is None:
            continue
        before = text[:match.start()]
        found.append((("ratio", top / _DENOMINATORS[match.group("d").lower()], relation(before), bool(_APPROX.search(before)), ""), match.group(0)))
        taken.append(match.span())
    for match in _NUMBER.finditer(text):
        if any(a <= match.start() < b for a, b in taken):
            continue
        value = _value(match)
        if value is None:
            continue
        raw = match.group("d") or ""
        unit = (match.group("u") or "").strip().lower()
        if not unit and raw.isdigit() and len(raw) == 4 and 1900 <= value <= 2100:
            continue
        before = text[:match.start()]
        if unit.startswith(("%", "percent", "per")):
            kind, value = "ratio", value / 100
        elif unit:
            kind = "ratio"
        else:
            kind = "count"
        noun = _phrase(text, match.start(), match.end())[0] if kind == "count" else ""
        found.append(((kind, value, relation(before), bool(_APPROX.search(before)), noun), match.group(0)))
    return found


_KIBI = 1.024


def _kilo(match):
    return isinstance(_value(match), Kilo)


def same_number(value, kilo, stated):
    """Whether a written value names a stated one: exactly, or for a k-suffixed value anywhere from n x 1000 to n x 1024 (32k names 32,768; 8k does not)."""
    if kilo:
        return value * (1 - 1e-9) <= stated <= value * _KIBI * (1 + 1e-9)
    return abs(value - stated) <= abs(stated) * 1e-9


def _stated_values(text):
    """The values of the numbers `text` states, however written (digits, separators, words, scale words or suffixes): a claim that writes one of them differently still names it."""
    values: set[float] = set()
    for sentence in split_sentences(" ".join(str(text).split())):
        for match in _NUMBER.finditer(sentence):
            value = _value(match)
            if value is not None:
                values.update((value, value * _KIBI) if _kilo(match) else (value,))  # a stated 32k names 32,000 or 32,768
    return values


_INF = float("inf")


def _interval(value, relation, approximate=False):
    """(low, low included, high, high included): the values a quantity allows. 'more than 8' is (8, inf), 'at most 8' is (-inf, 8], '8' is [8, 8] and 'about 8' is [6.8, 9.2]. The relation words are read with
    'no more than' and 'no fewer than' before 'more than' and 'fewer than' (see _quantities)."""
    if relation == "eq" and isinstance(value, Kilo):
        return (value, True, value * _KIBI, True)
    if relation == "eq":
        tolerance = abs(value) * 0.15 if approximate else 0.0  # 'about 8' allows 15% either way; a plain 8 is 8
        return (value - tolerance, True, value + tolerance, True)
    return {"lt": (-_INF, False, value, False), "le": (-_INF, False, value, True), "gt": (value, False, _INF, False), "ge": (value, True, _INF, False)}[relation]


def _within(inner, outer):
    """Every value `inner` allows is one `outer` allows."""
    low_ok = outer[0] < inner[0] or (outer[0] == inner[0] and (outer[1] or not inner[1]))
    high_ok = inner[2] < outer[2] or (inner[2] == outer[2] and (outer[3] or not inner[3]))
    return low_ok and high_ok


def _apart(a, b):
    """No value is allowed by both."""
    def below(x, y):
        return x[2] < y[0] or (x[2] == y[0] and not (x[3] and y[1]))
    return below(a, b) or below(b, a)


def compare_quantities(claimed, stated):
    """'supports' when every value the stated quantity allows satisfies the claim (a passage's 'at least 8' supports 'more than 4'; '12' supports 'more than 8'), 'contradicts' when none does ('more than 8' against
    a claimed 4), else 'open' (the passage neither confirms nor rules the claim out: 'at most 8' against a claimed 6). Each is (value, relation, approximate); a stated value is taken as written, even with 'about'."""
    claim = _interval(*claimed)
    passage = (stated[0], True, stated[0], True) if stated[1] == "eq" and not isinstance(stated[0], Kilo) else _interval(stated[0], stated[1])  # a stated value is a point; a stated 32k is the span 32,000-32,768
    if _within(passage, claim):
        return "supports"
    return "contradicts" if _apart(passage, claim) else "open"


_ONE_PRONOUN = re.compile(r"\bone\s+(?:is|are|was|were|can|may|might|will|would|should|could|must|of|has|have|does|did|or|to|that|which|who|where|when)\b|\b(?:another|the\s+other|others|each\s+other)\b|\b(?:no|every|any|which|each|any|this|that|the)\s+one\b|\bones\b", re.IGNORECASE)


def _article(quantity, written, context=""):
    """A count of one that is not a stated quantity: 'a'/'an', a bare 'one' with no counted noun, or a 'one' used as a pronoun ('one response is preferred over another', 'one is preferred', 'the one that...'). 'single' and '1' are counts, and so
    is 'one' before a counted noun in a sentence that does not use it as a pronoun: 'routed to one expert' states a quantity, so 'routed to two experts' contradicts it (21 Dec 2026)."""
    if quantity[0] != "count" or quantity[1] != 1:
        return False
    written = written.lower()
    if written in ("a", "an"):
        return True
    return written == "one" and (not quantity[4] or bool(_ONE_PRONOUN.search(context)))


_COMPARATOR_PHRASE = re.compile(rf"\b(?:(?:no|not)\s+)?(?:(?:fewer|less|more|greater|larger|higher|smaller|lower)\s+than|at\s+(?:least|most)|up\s+to|a\s+(?:maximum|minimum)\s+of|over|above|under|below|exceed(?:s|ed|ing)?)"
                                rf"\s+(?=(?:about\s+|approximately\s+|roughly\s+)?(?:\d|(?:{_alternatives(_NUMBER_WORDS)})\b|an?\s+(?:hundred|{_SCALE})\b))", re.IGNORECASE)


def without_comparators(text):
    """`text` with the words that bound a number removed ('no more than 8' -> '8', 'at least 8' -> '8'): they state a range, which the quantity rules compare, not a negation or a direction of change, so the polarity,
    antonym and direction rules must not read 'no', 'more', 'least' or 'fewer' in them."""
    return _COMPARATOR_PHRASE.sub("", str(text))


_RELATION_WORDS = {"eq": "", "lt": "fewer than", "le": "at most", "gt": "more than", "ge": "at least"}


def _said(value, relation):
    return f"{_RELATION_WORDS[relation]} {show_number(value)}".strip()


def quantity_conflict(claim, sentence):
    """The reason a claim's quantity disagrees with the same-kind quantity the passage sentence states, else ''. A stated range counts too ('more than 8' rules out a claimed 4); the claim is contradicted only when
    no stated quantity of its kind allows its value. Counts are compared only when they count the same noun, and a claim with no number of a kind the sentence states is never judged here."""
    stated = [q for q, written in _quantities(sentence) if not _article(q, written, sentence)]
    for claimed in (q for q, written in _quantities(claim) if not _article(q, written, claim)):
        peers = [q for q in stated if q[0] == claimed[0] and (claimed[0] == "ratio" or (q[4] == claimed[4] and claimed[4]))]  # a count with no counted noun is not compared
        peers = [q for q in peers if not _other_qualifier(claimed[1], claim, q[1], sentence)]  # 47B total and 13B active parameters count different things (24 Dec 2026): neither rules the other out
        if peers and all(compare_quantities((claimed[1], claimed[2], claimed[3]), (peer[1], peer[2])) == "contradicts" for peer in peers):
            return f"the claim says {_said(claimed[1], claimed[2])} where the passage sentence states {', '.join(_said(p[1], p[2]) for p in peers)}"
    return ""


_SCIENTIFIC = re.compile(r"(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)\s*(?:[eE]\s*([-+\u2212]?\d+)|[x\u00d7]\s*10\s*\^?\s*([-+\u2212]?\d+))(?![A-Za-z0-9])")


def _scientific(text):
    """The values written in scientific notation ("3e-4", "3 x 10^-4", "1.5e5"): the ordinary number reader skips them, so a learning rate of 3e-3 was never compared with one of 3e-4."""
    values = set()
    for match in _SCIENTIFIC.finditer(text):
        exponent = (match.group(2) or match.group(3)).replace("\u2212", "-")
        values.add(float(f"{match.group(1)}e{exponent}"))
    return values


def _decimals(text):
    """The decimal fractions a text writes (0.0003, .5): values that a scientific notation can state in another form."""
    return {float(m.group(0)) for m in re.finditer(r"(?<![\w.])\d*\.\d+(?![\w.]*\d*e)", _SCIENTIFIC.sub(" ", text))}


_DECIMAL = re.compile(r"(?<![\w.])\d*\.\d+(?![\w.]*\d)")
_NAMED_AFTER = re.compile(r"^\s*(?:for|as)\s+(?:(?:the|a|an|its|our)\s+)?((?:[A-Za-z][A-Za-z\-]*\s+){0,2}(?:rate|decay|temperature|coefficient|epsilon|momentum|ratio|smoothing|threshold|weight|penalty|dropout|size))\b", re.IGNORECASE)
_SET_TO = re.compile(r"\b(?:set|fixed|equals?|chosen|values?|kept)\s*(?:to|at|of|as|is|are|be)?\s*$", re.IGNORECASE)


def _settings(sentence):
    """[(value, words of the setting it is the value of)] for the small or large values a sentence writes in scientific or decimal notation: "the weight decay is 1e-3 and the learning rate is 1e-2" gives 0.001 to the weight decay and
    0.01 to the learning rate. "The learning rate and weight decay are 1e-4 and 1e-2, respectively" is read in order. A value whose setting cannot be read has no words."""
    text = " ".join(str(sentence).split())
    spans = [(m.start(), m.end(), next(iter(_scientific(m.group(0))))) for m in _SCIENTIFIC.finditer(text)]
    spans += [(m.start(), m.end(), float(m.group(0))) for m in _DECIMAL.finditer(text) if not any(a <= m.start() < b for a, b, _ in spans)]
    spans.sort()
    masked = text
    for start, end, _ in spans:  # a value is not a word of the setting named before the next one
        masked = masked[:start] + "," * (end - start) + masked[end:]
    if spans and re.search(r"\brespectively\b", text, re.IGNORECASE):
        named = [part for part in re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+", re.split(r"\b(?:is|are|was|were|of|to|at)\b(?!.*\b(?:is|are|was|were|of|to|at)\b)", masked[:spans[0][0]])[0]) if part.strip()]
        phrases = [_bearer(part, len(part), len(part)) for part in named]
        return [(value, phrase) for (_, _, value), phrase in zip(spans, phrases)] if len(phrases) == len(spans) else [(value, []) for _, _, value in spans]
    found = []
    for start, end, value in spans:
        after = _NAMED_AFTER.match(masked[end:])
        before = _SET_TO.sub("", masked[:start])
        found.append((value, _bearer(after.group(1), len(after.group(1)), len(after.group(1))) if after else _bearer(before + masked[end:], len(before), len(before))))
    return found


def _setting_conflict(claim, sentence):
    """The reason the claim gives a setting a value the sentence gives to another one, else "". The sentence must state a value for the claim's own setting (the closest match when it names several, such as a peak and a final
    learning rate) and no such value may equal the claimed one; 0.01, 1e-2 and 1 x 10^-2 are one value."""
    if not (_scientific(claim) or _scientific(sentence)):
        return ""  # ordinary numbers are bound to what they count by the quantity rules
    stated = _settings(sentence)
    for value, setting in _settings(claim):
        same = [(len(set(setting) & set(other)), v) for v, other in stated if _same_bearer(setting, other)]
        closest = [v for shared, v in same if shared == max(s for s, _ in same)]
        if closest and not any(abs(v - value) <= abs(v) * 1e-9 for v in closest):
            return f"the claim says {value:g} for the {' '.join(setting)} where the passage sentence states {', '.join(f'{v:g}' for v in sorted(set(closest)))}"
    return ""


def _notation_backed(claim, sentences):
    """True when every number of the claim is a decimal that a sentence states for the same setting in scientific notation ("0.01" for "1e-2"): one value written in another way."""
    decimals = _settings(claim)
    values = [value for value, *_ in quantity_phrases(claim)]
    stated = [pair for sentence in sentences if _scientific(sentence) for pair in _settings(sentence)]
    return bool(values) and all(any(abs(v - value) <= abs(v) * 1e-9 for v, _ in decimals) for value in values) \
        and all(any(abs(w - value) <= abs(w) * 1e-9 and _same_bearer(setting, other) for w, other in stated) for value, setting in decimals)


def _scientific_conflict(claim, sentence):
    """The reason a claim's scientific-notation value is not what the passage sentence states: another value for the same setting, or none of the values it states. "" otherwise."""
    bound = _setting_conflict(claim, sentence)
    if bound:
        return bound
    claimed, stated = _scientific(claim), _scientific(sentence)
    if stated and not claimed:  # "0.1" against "1e-2": a plain decimal is compared with the scientific values the sentence states
        claimed = _decimals(claim)
    elif claimed and not stated:
        stated = _decimals(sentence)
    missing = sorted(v for v in claimed if stated and not any(abs(v - w) <= abs(w) * 1e-9 for w in stated))
    return f"the claim says {missing[0]:g} where the passage sentence states {', '.join(f'{w:g}' for w in sorted(stated))}" if missing else ""


_GROWTH = (("constant", r"\bconstant(?:ly)?\b|\bO\(1\)"), ("logarithmic", r"\blogarithmic(?:ally)?\b|\bO\(log\s*n\)"), ("sublinear", r"\bsub-?linear(?:ly)?\b"), ("linear", r"\blinear(?:ly)?\b|\bO\(n\)"),
           ("quadratic", r"\bquadratic(?:ally)?\b|\bO\(n\s*(?:\^\s*2|\u00b2)\)"), ("cubic", r"\bcubic(?:ally)?\b|\bO\(n\s*(?:\^\s*3|\u00b3)\)"), ("exponential", r"\bexponential(?:ly)?\b|\bO\(2\^n\)"))


def _growth_clash(claim, best):
    """(claimed, stated) when the claim and the passage sentence each name how a cost grows (linearly, quadratically, exponentially, O(n)...) and name no class in common."""
    def classes(text):
        found = {name for name, pattern in _GROWTH if re.search(pattern, text, re.IGNORECASE)}
        return found - {"linear"} if "sublinear" in found else found  # "sublinear" contains "linear"
    claimed, stated = classes(claim), classes(best)
    if claimed and stated and not claimed & stated:
        return sorted(claimed)[0], sorted(stated)[0]
    return None


_ASSIGNED = re.compile(r"\b(?P<verb>[a-z]+(?:ed|en|ing))\s+(?:on|with|using|from|for)\s+(?:the\s+|a\s+|an\s+)?(?P<object>[a-z][a-z0-9-]*)", re.IGNORECASE)


def _assignment_swap(claim, best):
    """(verb, other verb) when the claim and the passage sentence each pair two verbs with two objects ("pretrained on code ... fine-tuned on text") and the claim hands each verb the other's object."""
    def pairs(text):
        found: dict[str, str] = {}
        for match in _ASSIGNED.finditer(text):
            found.setdefault(match["verb"].lower(), match["object"].lower())
        return found
    claimed, stated = pairs(claim), pairs(best)
    shared = [v for v in claimed if v in stated]
    for i, a in enumerate(shared):
        for b in shared[i + 1:]:
            if claimed[a] != claimed[b] and claimed[a] == stated[b] and claimed[b] == stated[a]:
                return a, b
    return None


_MARKERS = (("except", re.compile(r"\b(?:except|excluding|excludes?|other than|apart from)\b", re.I)), ("including", re.compile(r"\b(?:including|includes?|inclusive of)\b", re.I)),
            ("unless", re.compile(r"\b(?:unless|only if|provided that)\b", re.I)), ("even if", re.compile(r"\b(?:even if|even when|regardless of|whether or not)\b", re.I)))
_OPPOSED_MARKERS = (("except", "including"), ("unless", "even if"))


def _marker_clash(claim, best):
    """(claimed, stated) when the claim leaves in what the passage sentence leaves out ("including" for "except") or lets a condition not matter that the sentence makes one ("even if" for "unless"), and the claim does not also use the sentence's own marker."""
    claimed = {name for name, pattern in _MARKERS if pattern.search(claim)}
    stated = {name for name, pattern in _MARKERS if pattern.search(best)}
    for a, b in _OPPOSED_MARKERS:
        for x, y in ((a, b), (b, a)):
            if x in claimed and y in stated and y not in claimed and x not in stated:
                return x, y
    return None


_POSITIONS = {"first": "first", "initial": "first", "second": "second", "third": "third", "last": "last", "final": "last", "previous": "previous", "next": "next"}


def _position_clash(claim, best):
    """(claimed, stated) when the claim and the passage sentence each name a position ("first layer", "last 1000 steps") and name none in common: "the second layer" is not "the first layer"."""
    claimed = {_POSITIONS[w] for w in re.findall(r"[a-z]+", claim.lower()) if w in _POSITIONS}
    stated = {_POSITIONS[w] for w in re.findall(r"[a-z]+", best.lower()) if w in _POSITIONS}
    if claimed and stated and not claimed & stated:
        return sorted(claimed)[0], sorted(stated)[0]
    return None


def _words(text):
    return set(re.findall(r"[a-z]+", text.lower()))


def check(answer, passages, known_text=""):
    """[problem] for the claims of `answer` that the cited `passages` (sentences) and the given facts do not support; [] when every claim is supported. A problem says which claim failed and why.
    Use `assess` for the typed verdict of every claim."""
    return [item["reason"] for item in assess(answer, passages, known_text) if item["verdict"] != SUPPORTED]


SUPPORTED, CONTRADICTED, INSUFFICIENT = "supported", "contradicted", "insufficient_evidence"
VERDICTS = (SUPPORTED, CONTRADICTED, INSUFFICIENT)


def _passage_sentences(passage):
    """The sentences of one evidence passage (29 Dec 2026). A table-row passage ("Table 2 (caption) row X: ...") stays one sentence whatever its caption says: a caption of several sentences
    ("... Mixtral outperforms or matches Llama 2 70B performance ...") used to cut the row in two, so the row was no longer a row and the caption's comparison was read as evidence for
    its cells. The caption's own sentences follow as sentences of their own, so a claim about the caption is still checked against it."""
    flat = " ".join(str(passage).split())
    match = _TABLE_ROW_SENTENCE.match(flat)
    if not match:
        return split_sentences(flat)
    caption = match.group("caption")
    return [flat, *(s for s in split_sentences(caption) if len(s.split()) > 3 and s != caption)]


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
    every = [s for passage in passages for s in _passage_sentences(passage)]
    for claim in claims_of(answer, support):
        terms = _terms(without_comparators(claim)) or _terms(claim)  # "fewer than 10 examples": the bound is the quantity rules' to compare, not a term the passage must repeat (23 Dec 2026)
        if len(terms) > 2:
            terms = {t for t in terms if not (t in _NUMBER_WORDS and t not in support_terms)} or terms  # "eight experts" for "8 experts": the number is the quantity rules' to compare, not a term the passage must spell the same way
        if any(_same_steps(claim, s) for s in every) and len(_without_order_words(terms)) >= 2:
            terms = _without_order_words(terms)  # "A comes before B" restates "first A, then B": the ordering words are not content the passage must repeat (19 Dec 2026)
        related = [s for s in every if len(terms & _terms(s)) >= (1 if _MEASURE_WORD.search(claim) or _names_a_value(claim) else 2)]
        spanned = _table_cell_verdict(claim, every) or _table_change_verdict(claim, every) or _span_verdict(claim, every)
        if not spanned and any(_unit_clash(claim, s) or _split_clash(claim, s) for s in every if len(terms & _terms(s)) >= 1):
            fail("contradicted", f"{claim!r} gives a duration in a unit or a count for a dataset split that the passage states for something else")
            continue
        family = next((clash for clash in (_family_clash(claim, s) for s in related) if clash), None) or (_schedule_clash(claim, " ".join(related)) if related else None)  # every related sentence at once: a later "then decayed" sentence is another phase
        if family:
            fail("contradicted", f"{claim!r} names {family[1]} as the {family[0]} where the passage names {family[2]}")
            continue
        if related and (_qualifier_clash(claim, related) or any(_constraint_clash(claim, s) for s in related)):
            fail("contradicted", f"{claim!r} gives a value or a regulariser that the passage states for a different measurement or term")
            continue
        in_passages = {t for t in terms if _present(t, support_terms, synonyms)}
        if _FROM_TO.search(claim) and _FROM_TO.search(support):  # "increased from 60% to 70%" against "decreased from 70% to 60%" (24 Dec 2026): the opposite direction word is the
            in_passages |= {t for t in terms if _opposed_direction(t, support_terms)}  # same term read the other way, so the ends of the change, not coverage, decide
        if len(terms) < MIN_TERMS:  # a short claim whose predicate the passage states the opposite of ("deterministic" against "stochastic"): the opposition rules below, not coverage, decide
            in_passages |= {t for t in terms if t in _opposed_in(claim, support)}
        covered = in_passages | {t for t in terms if _present(t, known_terms, synonyms)}
        if spanned and spanned[0] != SUPPORTED:
            fail(spanned[0], f"{claim!r}: {spanned[1]}")
            continue
        if spanned:  # "between 32 and 128" backed by a batch size of 64: the ends of the span are the span rules' to compare, not terms or names the passage must repeat
            in_passages, covered = in_passages | terms, covered | terms
        if any(_same_comparison(claim, s) for s in every):  # "performs better than B" restates "outperforms B": the comparison words are the rules' to compare, not terms to repeat
            in_passages, covered = in_passages | terms, covered | terms
        if len(covered) / len(terms) < MIN_COVERAGE or len(in_passages) < min(2, len(terms)):
            fail("insufficient_evidence", f"{claim!r} is not covered by the cited passages ({len(in_passages)} of {len(terms)} of its terms occur in them)")
            continue
        overlapping = [sentence for sentence in (s for passage in passages for s in _passage_sentences(passage)) if len(terms & _terms(sentence)) >= (min(3, len(terms)) if _states_a_ratio(claim) and len(terms) >= 2 else 3)]  # a short percentage claim ("The win rate is 61%.") shares all of its terms
        conflict = next((reason for reason in (quantity_conflict(claim, sentence) for sentence in overlapping if not _qualified_backed(claim, sentence)) if reason), "") if overlapping and not any(not quantity_conflict(claim, sentence) for sentence in overlapping if quantities(sentence)) else ""
        if not conflict:
            close = [sentence for sentence in every if len(terms & _terms(sentence)) >= min(2, len(terms))]  # "The learning rate is 3e-4." names two terms: enough to say which value the sentence states
            conflict = next((reason for reason in (_scientific_conflict(claim, sentence) for sentence in (overlapping or close)) if reason), "")
        if conflict and not spanned:
            fail("contradicted", f"{claim!r}: {conflict}")
            continue
        shared_best = max([s for passage in passages for s in _passage_sentences(passage)] or [support], key=lambda s: len(terms & _terms(s)))
        held: list[Any] = []
        universal = _universal_clash(without_comparators(claim), without_comparators(shared_best)) or _only_list_clash(claim, shared_best)  # before the share rules, which only call "all" unproven where "only the" says otherwise
        if universal:
            fail("contradicted", f"{claim!r} says {universal[0]} where the passage sentence {shared_best!r} says {universal[1]}")
            continue
        share = _proportion_clash(claim, shared_best, held)  # "half of the experts" against "2 of 8 experts": a share compared with the stated part of the whole
        if share:
            fail(share[0], f"{claim!r} {share[1]}")
            continue
        if held:  # a share the stated ratio backs ("less than a third" of 13B/47B): its own words are covered
            covered = covered | {t for a, b in held for t in _terms(claim[a:b])}
        every_sentence = [s for passage in passages for s in _passage_sentences(passage)] + split_sentences(" ".join(known_text.split()))
        bound = None if any(_qualified_backed(claim, s) for s in every_sentence) or _notation_backed(claim, every_sentence) else quantity_binding(claim, every_sentence)  # "47B in total" backs "47B parameters in total": the qualifier is its binding
        if bound and not spanned:
            fail(bound[0], f"{claim!r}: {bound[1]}")
            continue
        stated = _stated_values(support + " " + known_text)
        restated = [m.span() for m in _NUMBER.finditer(claim) if _value(m) is not None and (any(same_number(_value(m), _kilo(m), v) for v in stated)
                    or (_is_proportion(m.group(0).strip(), claim[m.end():]) and _percent_named(_value(m), [support]) != _value(m)))]  # 1.5M, 1.5 million and 1,500,000 are one number written three ways
        known_scientific = _scientific(support + " " + known_text) | _decimals(support + " " + known_text)
        restated += [m.span() for m in _SCIENTIFIC.finditer(claim) if _scientific(m.group(0)) <= known_scientific]  # 3e-4 is not a name when the passage states 3e-4 or 3 x 10^-4 (19 Dec 2026)
        restated += [span for span, _ in _phrase_spans(claim)] + held + ([m.span() for m in re.finditer(r"[^\s,;]*\d[^\s,;]*", claim)] if spanned else [])  # every count the claim states passed quantity_binding: a stated range or value backs it ('more than 8 heads' from '12 heads'), so its digits need not recur
        entities = {m.group(0).lower() for m in _ENTITY.finditer(claim) if not any(a <= m.start() and m.end() <= b for a, b in restated)} | {m.group(0).lower() for m in _CAPITALISED.finditer(claim)} | {n.lower() for n in registry if re.search(rf"(?<![A-Za-z]){re.escape(n)}(?![A-Za-z])", claim, re.IGNORECASE)}
        missing = sorted(e for e in entities if not (spanned and _cell_conditions(e) in ("cot", "standard")) and e not in support_lower and e not in known_lower and e.rstrip("s") not in support_lower and not (e.isalpha() and len(e) <= 6 and _acronym_ok(e, support + " " + known_text, aliases)))
        if missing:
            fail("insufficient_evidence", f"{claim!r} names {', '.join(missing)}, which the cited passages do not mention")
            continue
        sentences = [s for passage in passages for s in _passage_sentences(passage)] or [support]
        best = max(sentences, key=lambda s: len(terms & _terms(s)))
        plain, plain_best = without_comparators(claim), without_comparators(best)  # 'no more than 8', 'at least 8': ranges for the quantity rules, not a negation or a direction
        opposites = _prefix_clash(plain, plain_best)
        if opposites and not opposites[2]:
            fail("contradicted", f"{claim!r} says {opposites[0]} where the passage sentence {best!r} says {opposites[1]}")
            continue
        state = _state_clash(plain, plain_best)
        if state and _negated(plain) == _negated(plain_best):
            fail("contradicted", f"{claim!r} says {state[0]} where the passage sentence {best!r} says {state[1]} of the same thing")
            continue
        if _negated(plain) != _negated(plain_best) and not opposites and not _NEGATION.search(known_text[:0]) and not _frozen_restated(plain, plain_best):
            fail("contradicted", f"{claim!r} differs in polarity (negation) from the passage sentence {best!r}")
            continue
        if _dependence_clash(claim, best):
            fail("contradicted", f"{claim!r} says the quantity does not depend on what the passage sentence {best!r} ties it to, or the reverse")
            continue
        claim_list, best_list = re.findall(r"[a-z]+", plain.lower()), re.findall(r"[a-z]+", plain_best.lower())
        clash = next((f"{a}/{b}" for a, b in ANTONYMS if not _coordinated(plain_best, a, b) and (a in claim_list or b in claim_list) and (a in best_list or b in best_list)
                      and (claim_list.count(a), claim_list.count(b)) != (best_list.count(a), best_list.count(b))
                      and not _clause_explains(plain, plain_best, {w for w in (a, b) if w in claim_list}, {a, b} - set(claim_list))), None)
        flipped = next((f"{a}/{b}" for a, b in ANTONYMS if _COMPARATOR.search(plain) and _COMPARATOR.search(plain_best) and all(w in claim_list and w in best_list for w in (a, b)) and (claim_list.index(a) < claim_list.index(b)) != (best_list.index(a) < best_list.index(b))), None)
        direction = _direction_clash(claim_list, best_list)
        if direction and _other_compared_amount(plain, plain_best):
            direction = ""  # "more heads than" against "fewer layers than": amounts of two different things, so no direction is opposed (25 Dec 2026)
        if direction and _clause_explains(plain, plain_best, (_UP | _DOWN) & set(claim_list), (_DOWN if _UP & set(claim_list) else _UP) - set(claim_list)):
            direction = ""  # the opposite direction word belongs to another clause of the passage sentence, which the claim does not restate
        clash = clash or direction or _relation_clash(plain, plain_best) or None
        if clash and f" {' '.join(claim_list)} " in f" {' '.join(best_list)} ":
            clash = None  # the claim is a stretch of the passage sentence word for word: the opposite word stands in the rest of it, about something else
        if clash and "/" in clash and _pair_of_facts(plain, plain_best, clash.split("/")):
            clash = None  # "the encoder is frozen while the decoder is updated" states a fact about each member: a claim about one of them is checked against its own clause (23 Dec 2026)
        if clash and (_same_sides(plain, plain_best) or _same_steps(plain, plain_best) or _frozen_restated(plain, plain_best) or _mirrored_quantity(plain, plain_best)
                      or _mirrored_antonyms(plain, plain_best, clash) or _other_compared_amount(plain, plain_best)):
            clash = None  # "higher on short than on long" is "lower on long than on short": the mirrored wording of one comparison
        if clash and "/" in clash and clash not in ("up/down", "down/up") and _clash_cancelled(clash, plain, claim_list, best_list):
            clash = None  # "prevents moving far" says close, "does not generalize" says overfits: the claim negates the opposite word it uses
        if ((clash and "/" in clash) or flipped) and _clausewise_agrees(plain, plain_best):
            clash, flipped = None, None  # "improves accuracy but hurts perplexity" restates "hurts perplexity but improves accuracy" clause by clause, in the other order (27 Dec 2026)
        if not clash and not flipped:
            clash = _clausewise_effect_clash(plain, plain_best) or None  # "reduces overfitting but increases training time" against the swapped sentence (27 Dec 2026)
        if clash or flipped:
            fail("contradicted", f"{claim!r} uses the opposite ({clash or flipped}) of the passage sentence {best!r}")
            continue
        attribute = _other_attribute(plain, plain_best)
        if not attribute and _other_compared_amount(plain, plain_best):
            attribute = (str((_quantity_comparison(plain) or ("",) * 4)[3]), str((_quantity_comparison(plain_best) or ("",) * 4)[3]))  # an amount of another thing ("heads" against "layers")
        if attribute:
            fail("insufficient_evidence", f"{claim!r} compares {attribute[0]} where the passage sentence {best!r} compares {attribute[1]}")
            continue
        reversal = (not _clausewise_agrees(plain, plain_best) and _order_reversal(plain, plain_best)) or _comparison_reversal(plain, plain_best) or _quantity_reversal(plain, plain_best) or _preference_reversal(plain, plain_best) or _sequence_reversal(plain, plain_best)
        if reversal:
            fail("contradicted", f"{claim!r} reverses {reversal} of the passage sentence {best!r}")
            continue
        qualified = _qualified_value_clash(plain, plain_best)
        if qualified:
            fail("contradicted", f"{claim!r} binds a number to the wrong qualifier: {qualified} in the passage sentence {best!r}")
            continue
        swap = _assignment_swap(plain, plain_best)
        if swap:
            fail("contradicted", f"{claim!r} gives {swap[0]} what the passage sentence {best!r} gives {swap[1]}")
            continue
        growth = _growth_clash(plain, plain_best)
        if growth:
            fail("contradicted", f"{claim!r} says {growth[0]} growth where the passage sentence {best!r} says {growth[1]}")
            continue
        marker = _marker_clash(plain, plain_best)
        if marker:
            fail("contradicted", f"{claim!r} says {marker[0]} where the passage sentence {best!r} says {marker[1]}")
            continue
        position = _position_clash(plain, plain_best)
        if position:
            fail("contradicted", f"{claim!r} says {position[0]} where the passage sentence {best!r} says {position[1]}")
            continue
        wh = _wh_mismatch(claim, support_terms, synonyms)
        if wh:
            fail("contradicted", f"{claim!r} says what is predicted or decided with terms the passages do not give for it ({wh})")
            continue
        substituted = _substitution(claim, best, support_terms | known_terms, synonyms)
        if substituted:
            fail("insufficient_evidence", f"{claim!r} puts {' '.join(substituted[0])!r} where the passage sentence {best!r} says {' '.join(substituted[1])!r}, and the passages never say {' '.join(substituted[0])!r}")
            continue
        negated_opposite = {t for t in terms if _PREVENTS.search(claim) and any(t == a[:len(t)] or a.startswith(t) for a, b in ANTONYMS for w in (a, b) if w.startswith(t) and _present(b if w == a else a, support_terms, synonyms))}
        novel = [t for t in terms if t not in covered and t not in negated_opposite]
        novel = [t for t in novel if t not in _NUMBER_WORDS]  # a count written as a word ("eight of the 64") was bound to its noun by quantity_binding above: the word is no new content (19 Dec 2026)
        if _durations(claim) and _durations(claim) <= _durations(support):  # '2 hours' written for the passage's '120 minutes': the unit word is the same span, not new content (21 Dec 2026)
            novel = [t for t in novel if not any(t.startswith(u[:3]) for u in _DURATION_UNITS)]
        if _frozen_restated(plain, plain_best):
            novel = [t for t in novel if not t.startswith(("updat", "train", "tune", "chang", "modif", "learn"))]  # "not updated" restates "frozen"
        if _same_steps(plain, plain_best):  # "comes before, "follows": the ordering words of a restated order are not new content (19 Dec 2026)
            novel = [t for t in novel if not t.startswith(("follow", "preced", "succe", "come", "befor", "after", "prior"))]
        if len(novel) / len(terms) > MAX_NOVEL:
            fail("insufficient_evidence", f"{claim!r} adds terms the passages do not have ({', '.join(sorted(novel))})")
            continue
        if _ALL_OF.search(claim) and _QUANTITY.search(best) and not _ALL_OF.search(best):
            fail("contradicted", f"{claim!r} says all where the passage sentence {best!r} counts a number")
            continue
        widened = _strengthened(claim, best) or (lambda q: (q.split(" where the passage says ")[0], q.split(" where the passage says ")[1]) if q else None)(_quantifier_clash(plain, plain_best))
        if widened:
            fail("contradicted", f"{claim!r} says {widened[0]} where the passage sentence {best!r} says {widened[1]}")
            continue
        loose = [w.lower() for w in _SCOPE.findall(claim) if w.lower() not in support_words and w.lower() not in known_words]
        if loose:
            fail("insufficient_evidence", f"{claim!r} claims more than the passages say ({', '.join(sorted(set(loose)))})")
    sentences = [s for passage in passages for s in _passage_sentences(passage)] or [support]
    for item in failed.values():
        if item["verdict"] == INSUFFICIENT and _opposes(item["claim"], sentences):
            item["verdict"] = CONTRADICTED  # the claim was first stopped for want of coverage, but the passage sentence it overlaps most says the opposite: that is a contradiction, not a gap
    return [failed.get(c) or {"claim": c, "verdict": SUPPORTED, "reason": ""} for c in claims_of(answer, support)]


_FIXED_WORDS = re.compile(r"\b(?:frozen|fixed|held\s+fixed|kept\s+fixed|static|untrained)\b", re.IGNORECASE)
_NOT_UPDATED = re.compile(r"\b(?:not|never|isn't|aren't|wasn't|weren't)\s+(?:being\s+)?(?:updated|trained|tuned|changed|modified|learned|fine-tuned|optimi[sz]ed)\b", re.IGNORECASE)


def _frozen_restated(claim, best):
    """True when the claim says a thing is 'not updated' (or trained, changed...) and the passage sentence says it is frozen or fixed: the same fact, so the negation is no polarity clash (19 Dec 2026)."""
    return bool(_NOT_UPDATED.search(claim) and _FIXED_WORDS.search(best) and not _NEGATION.search(_NOT_UPDATED.sub("", best)))


EDGE_ANCHOR = 2  # a slot at the start or end of the sentence counts only when at least this many shared content terms, in the same order, restate the rest of it (17 Dec 2026)
MAX_SUBSTITUTED, MAX_REPLACED, MAX_GAP = 1, 2, 1  # a substitution is one new claim term in the place of at most 2 passage terms, blocks joined across at most 1 shared term


# Words of scientific prose that say the same thing (16 Dec 2026), used only to tell a reworded slot from a substituted one in _substitution: a claim that puts one word of a group where the passage
# sentence has another of the same group is a rewording. Matched on whole stems (never by prefix, so "convolution" is not "conventional"). A list of equivalences, not of forbidden words.
REWORDINGS = (("contain", "consist", "comprise", "include", "hold"), ("achieve", "obtain", "attain", "reach", "get"), ("standard", "regular", "conventional", "typical", "usual", "common"),
              ("simple", "straightforward", "plain", "easy"), ("accelerate", "speed", "quicken"), ("use", "employ", "utilize", "utilise", "apply", "adopt"), ("propose", "introduce", "present"),
              ("improve", "enhance", "boost"), ("reduce", "mitigate", "lessen", "alleviate"), ("evaluate", "assess", "measure"), ("select", "pick", "choose"), ("limit", "restrict", "constrain", "bound"),
              ("remove", "eliminate", "drop"), ("show", "demonstrate", "indicate", "reveal"), ("require", "need"), ("compute", "calculate"), ("large", "big"), ("small", "little"),
              ("method", "approach", "technique"), ("model", "network"), ("fast", "quick", "rapid"), ("train", "fit"), ("allow", "enable", "permit", "let"), ("study", "examine", "investigate"),
              ("produce", "generate", "write", "create", "make", "yield"), ("describe", "outline"), ("send", "route"), ("compare", "contrast"), ("group", "set"))


_SLOT_OPENERS = frozenset("a an the with on of by to for from in at its their each every this that these those our".split())
_BE = frozenset("is are was were be been being".split())


def _noun_slot(text, term, initial=False):
    """True when the claimed term sits in a noun-phrase slot, right after an article, a determiner or a preposition ("on the validation set", "with a sigmoid", "by a learned router"), or is a
    manner adverb after a form of "be" ("is randomly initialised"). Rewording mostly swaps a verb or a participle ("is produced" for "is written"), which this cannot tell from a substitution, so
    those slots are left to the other rules; a substitution that changes what a sentence is about usually swaps a name or a property in a noun phrase."""
    words = re.findall(r"[A-Za-z][A-Za-z\-]*", text)
    return any(_stem(w.lower()) == term and ((i == 0 and initial) or (i > 0 and (words[i - 1].lower() in _SLOT_OPENERS or (words[i - 1].lower() in _BE and w.lower().endswith("ly")))))
               for i, w in enumerate(words))  # `initial`: the sentence's own first word, a subject noun phrase ("Sigmoid normalises ..."), for a slot at the start of the sentence


def _reworded(a, b):
    """True when two stemmed terms are words of one REWORDINGS group (inflections included)."""
    return any(any(_inflected(a, _stem(w)) or a == _stem(w) for w in group) and any(_inflected(b, _stem(w)) or b == _stem(w) for w in group) for group in REWORDINGS)


def _inflected(a, b):
    """True when two stemmed terms are forms of one word: they share at least 4 leading letters and differ only in the last 2 letters of each ("appli"/"apply", "random"/"randomly")."""
    common = len(next((p for p in (a[:n] for n in range(min(len(a), len(b)), 3, -1)) if b.startswith(p)), ""))
    return common >= 4 and len(a) - common <= 2 and len(b) - common <= 2


def _owned(term, text):
    """True for a term another rule decides: a negation, scope, direction, antonym or number word or the unit of a stated count (the polarity, scope, direction, antonym and quantity rules), or an
    acronym or a name with a digit (the entity rule). A substitution of such a word is left to that rule, which knows when a different word still says the same thing."""
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z0-9\-]*", text) if _stem(w.lower()) == term]
    lexicon = {w for pair in ANTONYMS for w in pair} | _UP | _DOWN | set(_NUMBER_WORDS) | {"million", "billion", "thousand", "hundred", "trillion"}
    numbers = [*_NUMBER_WORDS, "million", "billion", "thousand", "hundred", "trillion"]
    counted = re.findall(r"(?:\d[\d,.]*[A-Za-z]*|\b(?:" + "|".join(numbers) + r"))\s+([A-Za-z][A-Za-z\-]*)", text, re.IGNORECASE)  # "1,500,000 steps": the unit of a stated count
    return (any(w.lower() in lexicon or _NEGATION.fullmatch(w) or _SCOPE.fullmatch(w) or _ENTITY.fullmatch(w) or any(c.isdigit() for c in w) for w in words) or term in lexicon
            or any(_stem(unit.lower()) == term for unit in counted))


def _stem(word):
    from backend.session.context_retriever import _stem as stem

    return stem(word)


def _surface(text, term):
    """The word of `text` whose stem is `term`, as written (the stem itself when none is found)."""
    return next((w for w in re.findall(r"[A-Za-z][A-Za-z\-]*", text) if _stem(w.lower()) == term), term)


def _substitution(claim, best, available, synonyms):
    """(new terms, replaced terms) when the claim restates its best passage sentence term for term except for one short block where it uses terms that no cited passage (or given fact) has, and the sentence has terms
    there that the claim dropped: "validation set" for "test set", "sigmoid" for "softmax", "randomly initialised" for "initialised from the SFT model". This is structural alignment of the two
    sentences' content terms (difflib), not a word list: a synonym (retrieval.SYNONYMS, EQUIVALENTS) is never new, and a claim that only adds or only drops terms is left to the other rules. None
    otherwise."""
    from difflib import SequenceMatcher

    from backend.session.context_retriever import _terms as ordered

    mine, theirs = [t for t in ordered(claim) if t not in _IGNORED], [t for t in ordered(best) if t not in _IGNORED]
    blocks: list[list[int]] = []
    joinable = False
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, mine, theirs, autojunk=False).get_opcodes():
        if tag == "equal":
            joinable = joinable and i2 - i1 <= MAX_GAP  # a short run of shared terms may sit inside the block ("randomly initialised" / "initialised from the SFT model")
        elif joinable:
            blocks[-1][1], blocks[-1][3] = i2, j2
        else:
            blocks.append([i1, i2, j1, j2])
            joinable = True
    found = []
    for i1, i2, j1, j2 in blocks:
        added = [t for t in mine[i1:i2] if not _present(t, available, synonyms)]
        dropped = [t for t in theirs[j1:j2] if not _present(t, set(mine), synonyms)]
        added = [t for t in added if not any(_inflected(t, other) for other in theirs) and not _owned(t, claim)]  # "applied" for "apply" is one word inflected, not another term
        dropped = [t for t in dropped if not _owned(t, best)]
        if added and dropped and not any(_reworded(a, d) for a in added for d in dropped) and (_noun_slot(claim, added[0]) or (i1 == 0 and j1 == 0 and _noun_slot(claim, added[0], initial=True))):
            found.append((added, dropped))
    interior = bool(blocks) and 0 < blocks[0][0] and blocks[0][1] < len(mine) and 0 < blocks[0][2] and blocks[0][3] < len(theirs)  # shared terms on both sides of the slot
    edge = bool(blocks) and ((blocks[0][1] == len(mine) and blocks[0][3] == len(theirs) and min(blocks[0][0], blocks[0][2]) >= EDGE_ANCHOR)  # "... computed with a sigmoid" / "... with a softmax"
                             or (blocks[0][0] == 0 and blocks[0][2] == 0 and min(len(mine) - blocks[0][1], len(theirs) - blocks[0][3]) >= EDGE_ANCHOR))  # the first term swapped, the rest restated
    if (interior or edge) and len(blocks) == 1 and len(found) == 1 and len(found[0][0]) <= MAX_SUBSTITUTED and len(found[0][1]) <= MAX_REPLACED:  # the claim copies the sentence except for that one block: a rewording that moves terms is not a substitution
        return [_surface(claim, t) for t in found[0][0]], [_surface(best, t) for t in found[0][1]]
    return None


_COMPARATIVE_WORDS = frozenset("less more fewer higher lower larger smaller better worse greater faster slower above below most least".split())
_EFFECT_OBJECT = re.compile(r"\b(?=(?P<effect>[a-z]+)\s+(?:the\s+|its\s+|their\s+)?(?P<object>[a-z][a-z-]*))", re.IGNORECASE)


def _clause_effects(sentence):
    """{object term: effect word} for each clause of `sentence` that applies an effect word with a direction (an ANTONYMS member, or an up/down word) to an object: "reduces overfitting but
    increases training time" -> {overfit: reduces, train: increases}. An object with two effects in the sentence is left out (it is not one claim about it)."""
    opposed = {w for pair in ANTONYMS for w in pair} | _UP | _DOWN
    opposed = {w for w in opposed if len(w) > 3 and w.endswith(("s", "ed")) and w not in _COMPARATIVE_WORDS}  # an effect verb ("reduces", "hurt"s), not a comparative ("less") or a noun
    found: dict = {}
    for clause in _CLAUSE_SPLIT.split(sentence):
        for match in _EFFECT_OBJECT.finditer(clause or ""):
            effect = match.group("effect").lower()
            terms = _terms(match.group("object"))
            if effect in opposed and terms and match.group("object").lower() not in _STOP_WORDS:
                for term in terms:
                    found[term] = None if term in found and found[term] != effect else effect
    return {term: effect for term, effect in found.items() if effect}


def _opposite_effects(a, b):
    return a != b and ((a, b) in ANTONYMS or (b, a) in ANTONYMS or (a in _UP and b in _DOWN) or (a in _DOWN and b in _UP))


def _clausewise_effect_clash(claim, best):
    """"effect/opposite" when a clause of the claim applies an effect to an object that a clause of the passage sentence applies the opposite effect to, else "". Each object is compared
    with its own clause, so words of the pair standing elsewhere in either sentence (the other clause's effect) cancel nothing (27 Dec 2026)."""
    mine, theirs = _clause_effects(claim), _clause_effects(best)
    for term, effect in mine.items():
        if term in theirs and _opposite_effects(effect, theirs[term]):
            return f"{effect}/{theirs[term]}"
    return ""


def _clausewise_agrees(claim, best):
    """True when the claim applies effects to two or more objects and the passage sentence applies the same effect to each of them, clause by clause."""
    mine, theirs = _clause_effects(claim), _clause_effects(best)
    return len(set(mine.values())) >= 2 and all(theirs.get(term) == effect for term, effect in mine.items())


def _coordinated(sentence, a, b):
    """True when the sentence names the two opposed words side by side ("the encoder and decoder", "keys, queries"): it does not set one against the other, so a claim about one of them is not opposed to it."""
    return bool(re.search(rf"\b(?:{a}|{b})\s*(?:,|and|or|and/or|/)\s*(?:{a}|{b})\b", sentence, re.IGNORECASE))


_CLAUSE_SPLIT = re.compile(r",?\s+(?:and|but|while|whereas)\s+|;\s*", re.IGNORECASE)
_AUX = re.compile(r"\b(?:is|are|was|were|be|been|has|have|had|can|will|may|must|uses?|used)\b", re.IGNORECASE)


def _clause_explains(claim, best, mine, theirs):
    """True when an opposition between `claim` and the passage sentence `best` lies between clauses of `best`, not between the claim and what it restates: one clause of `best` holds the
    claim's word of the pair (`mine`, exactly one word) and none of the opposite words (`theirs`), and every claim term that clause lacks is the sentence's subject. "Dropout is used only during
    training and is disabled at inference time" backs "Dropout is disabled at inference time"; it still contradicts "Dropout is disabled at training time" (disabled is not in the training clause)."""
    if len(mine) != 1:
        return False  # the claim uses both words of the pair (a swap) or none: the clause rule does not apply
    clauses = [c for c in _CLAUSE_SPLIT.split(best) if c and c.strip()]
    if len(clauses) < 2:
        return False
    # the subject ends at the first auxiliary, or else at the pair's own verb ("The auxiliary loss hurts perplexity but improves accuracy", 24 Dec 2026)
    verb = _AUX.search(clauses[0]) or re.search(r"\b(?:" + "|".join(map(re.escape, sorted(mine | theirs))) + r")\b", clauses[0], re.IGNORECASE)
    subject = _terms(clauses[0][:verb.start()]) if verb else set()
    shared = _terms(claim) & _terms(best)
    for clause in clauses:
        words = set(re.findall(r"[a-z]+", clause.lower()))
        if words & mine and not words & theirs and shared - _terms(clause) <= subject:
            return True
    return False


_STOP_WORDS = frozenset("""the a an its their his her our your each every this that these those of on in for with without and or but to at by as from than via per when while where which who whom whose if because since is are was were be been being has have had
can could may might must will would shall should do does did not no never it they we i you he she there here then thus so both all any some most only also over under between among during after before into through across within against about scratch""".split())
_BEARER_VERBS = frozenset("""produces produce gives give yields yield uses use performs perform outperforms outperform improves improve reaches reach achieves achieve learns learn provides provide acts act serves serve generalizes generalize predicts predict
makes make requires require shows show remains remain stays stay keeps keep kept held trained initialized initialised obtained started starting becomes become became leads lead helps help reduces reduce increases increase lowers lower raises raise fails fail works work allows allow""".split())


def _bearer(text, start, end):
    """The words of the noun phrase that a describing word at text[start:end] describes, the head last, [] when none is found: the phrase after it ("frozen encoder weights"), else the one before it, over the verb between them
    ("the encoder weights are kept frozen", "the model trained from scratch")."""
    def content(word):
        return word not in _STOP_WORDS and word not in _BEARER_VERBS and not word.endswith("ly")

    found: list[str] = []
    if not re.search(r"\bfrom\s+(?:(?:a|an|the|its)\s+)?$", text[:start], re.IGNORECASE):  # "fine-tuned from a pretrained checkpoint" says where the sentence's subject comes from, not what the checkpoint is
        for token in re.finditer(r"[A-Za-z][A-Za-z0-9\-]*|\S", text[end:]):
            word = token.group(0).lower()
            if not word[0].isalpha() or not content(word) or (found and word.endswith("ed")) or len(found) == _MAX_PHRASE:
                break
            found.append(_norm_word(word))
    if found:
        return found
    for word in reversed(re.findall(r"[a-z][a-z0-9\-]*|[,;:.]", text[:start].lower())):
        if found and (not word[0].isalpha() or not content(word) or word.endswith(("ed", "tuned"))):
            break
        if word[0].isalpha() and content(word) and not (not found and word.endswith(("ed", "tuned"))):
            found.append(_norm_word(word))
    return found[::-1]


def _same_bearer(a, b):
    """True when two noun phrases can be the same thing: the same head, and no modifier that sets them apart ("policy weights" and "reference weights" are two things, "model weights" and "weights" may be one)."""
    return bool(a) and bool(b) and _same_word(a[-1], b[-1]) and (len(a) == 1 or len(b) == 1 or bool(set(a[:-1]) & set(b[:-1])))


_OPPOSITE_PREFIX = re.compile(r"^(?:(?P<n>non-?|un)(?P<a>[a-z\-]{4,})|(?:in|im|ir|il)(?P<b>[a-z]{2,}(?:ent|ant|able|ible|ably|ibly|ently|antly|ate|ately|ete|etely|ect|ectly|ite|itely|ive|ively|al|ally|ar|arly|ency|ance|ence|acy|ity|cise|cisely|id)))$")
_DIS_MIS = re.compile(r"^(?:dis|mis)-?(?P<base>[a-z]{3,})$")
# the bases whose dis-/mis- form says their opposite: a closed list, since "discuss", "distribution", "display", "dispatch", "mission", "missing" and "mistake" are not opposites of anything
_DIS_MIS_BASES = frozenset("""agree agrees agreed agreement agreements similar similarity similarities aligned alignment align aligns classified classify classifies classification
classifications continuous continuity connected connect connects joint advantage advantages advantageous abled able proportionate proportionately entangled entangle
favored favoured favor favour trust trusted trusts interpret interprets interpreted interpretation labeled labelled label labels specified specification matched match
matches use used uses understand understood understanding informed information calibrated calibration approve approved approves honest ordered order allowed allow
allows enabled enable enables prove proves proved proven like likes liked satisfied satisfy obey obeys obeyed regard regards regarded""".split())
_NOT_OPPOSITES = frozenset("""invariant invariance invariants invariably indifferent inflammable invaluable invaluably intense intensive instance inherent inherently intent incident incidence import important impressive improvement impact unique uniform union universal
universe universally unit until unless unlike under understanding unfold imminent immanent instant instantly intuitive include implant instate inordinate""".split())  # the prefix of these is part of the word, or the word does not say the opposite ("invariant" is not the opposite of "variant")


_ANTONYM_WORDS = frozenset(word for pair in ANTONYMS for word in pair)


def _prefix_opposites(word):
    """The word a prefixed word is the opposite of (inefficient: efficient; non-linear and nonlinear: linear; unbiased: biased; gradient-free: gradient-based), "" when it carries no such prefix."""
    if word.endswith("-free"):
        return word[:-5] + "-based"
    match = _DIS_MIS.match(word)
    if match and match.group("base") in _DIS_MIS_BASES:  # disagree: agree, misaligned: aligned (24 Dec 2026); only listed stems, as most dis-/mis- words are no opposite (discuss, mission)
        return match.group("base")
    match = _OPPOSITE_PREFIX.match(word)
    return "" if match is None or word in _NOT_OPPOSITES else (match.group("a") or match.group("b"))


_STATES = (  # two states one thing cannot be in at once: (name, pattern) of each side
    (("fine-tuned", re.compile(r"\b(?:fine-?\s?)?tuned\b", re.IGNORECASE)), ("frozen", re.compile(r"\bfrozen\b", re.IGNORECASE))),
    (("trained from scratch", re.compile(r"\bfrom\s+scratch\b", re.IGNORECASE)), ("pretrained", re.compile(r"\bpre-?trained\b|\bfrom\s+(?:(?:a|an|the|its)\s+)?checkpoint\b", re.IGNORECASE))),
)
_HUMAN = r"(?:human|people|person|annotator|labell?er|crowd-?worker|contractor|volunteer|expert|author)s?"
_MACHINE = r"(?:(?:language\s+)?model|LLM|LM|GPT-?\d*|policy|policies|machine|system|network|decoder|algorithm)s?"
_MADE = r"(?:written|generated|authored|composed|produced|created)"
_AUTHORSHIP = (("human", re.compile(rf"\b(?:{_HUMAN}|hand)[- ]{_MADE}\b|\b{_MADE}\s+(?:manually|by\s+(?:(?!and\b)[\w-]+\s+){{0,3}}?(?:{_HUMAN}|hand)\b)|\bmanually\s+{_MADE}\b", re.IGNORECASE)),
               ("model", re.compile(rf"\b(?:{_MACHINE}|automatically|synthetically)[- ]{_MADE}\b|\b{_MADE}\s+(?:automatically|by\s+(?:(?!and\b)[\w-]+\s+){{0,3}}?{_MACHINE}\b)", re.IGNORECASE)))


def _stated_of(text, pattern):
    """[words of the thing described] for each place `text` says the state `pattern`. A stand-in ("the pretrained one") is the thing named last before it."""
    found = []
    for match in pattern.finditer(text):
        bearer = _bearer(text, *match.span())
        if bearer and bearer[-1] in ("one", "ones"):
            bearer = _bearer(text[:match.start()], match.start(), match.start())
        found.append(bearer)
    return found


def _pair_of_facts(claim, best, pair):
    """True when `best` names both members of an opposed pair in different clauses and the claim's member has a clause of its own there that shares the claim's other content terms ("... while the decoder weights are
    updated" for "The decoder weights are updated during fine-tuning."). The claim's member is then a subject of the passage, not the opposite of what it says."""
    words = re.findall(r"[a-z]+", best.lower())
    mine = [w for w in pair if w in re.findall(r"[a-z]+", claim.lower())]
    if len(mine) != 1 or not all(w in words for w in pair):
        return False
    other = next(w for w in pair if w != mine[0])
    rest = _terms(claim) - _terms(mine[0]) - {mine[0]}
    opposed = {w for a, b in ANTONYMS for w in (a, b)}
    claim_words = re.findall(r"[a-z]+", claim.lower())
    predicates = {w for w in claim_words if w != mine[0] and (w in opposed or any(a.search(w) or b.search(w) for a, b in _RELATION_PATTERNS))}  # what the claim says of its member
    clauses = re.split(r"\b(?:while|whereas|but|and|whilst)\b|[,;]", best, flags=re.IGNORECASE)
    # the object the claim's member acts on ("hurts accuracy"): a clause that gives the member another object, while the opposite word's clause has this one, is no clause of the claim's (26 Dec 2026)
    after = re.search(rf"\b{mine[0]}\s+(?:the\s+|its\s+|their\s+)?(?P<object>[a-z][a-z-]*)", claim, re.IGNORECASE)
    target = _terms(after.group("object")) if after and after.group("object").lower() not in _STOP_WORDS else set()
    for clause in clauses:
        found = re.findall(r"[a-z]+", clause.lower())
        if target and not target & _terms(clause) and any(other in re.findall(r"[a-z]+", c.lower()) and target & _terms(c) for c in clauses):
            continue
        if mine[0] in found and other not in found and len(rest & _terms(clause)) >= min(2, len(rest)) and predicates <= set(found):
            return True
    return False


def _state_clash(claim, best):
    """(claimed, stated) when the claim gives a thing one of two states that exclude each other and the passage sentence gives the SAME thing the other: tuned against frozen, trained from scratch against pretrained, written by people
    against generated by a model. The word alone opposes nothing: a frozen encoder does not make the model around it untuned, and "written by the model" is "generated by the model" (regression of 21 Dec 2026)."""
    for sides in (*_STATES, _AUTHORSHIP):
        for (mine, pattern), (theirs, opposite) in (sides, sides[::-1]):
            for thing in _stated_of(claim, pattern):
                if any(_same_bearer(thing, other) for other in _stated_of(best, opposite)) and not any(_same_bearer(thing, other) for other in _stated_of(best, pattern)) \
                        and not any(_same_bearer(thing, other) for other in _stated_of(claim, opposite)):
                    return (mine, theirs) if sides is not _AUTHORSHIP else (f"{mine}-written", f"{theirs}-written")
    return None


def _prefix_clash(claim, best):
    """(claim's word, passage's word, agree) when the claim and the passage sentence describe the same thing with a word and its prefixed opposite: "efficient" against "inefficient", "model-free" against "model-based".
    `agree` is True when exactly one of the two is negated ("not significant" says "insignificant"). None when either names both words, or they describe different things."""
    def described(text):
        return {m.group(0).lower(): m for m in re.finditer(r"[A-Za-z]+(?:-[A-Za-z]+)*", text)}

    def negated(text, match):
        return bool(re.search(r"(?:\b(?:not|never|no|cannot)|n't)\s+(?:\w+\s+)?$", text[:match.start()], re.IGNORECASE))

    mine, theirs = described(claim), described(best)
    for word, match in mine.items():
        for other in ([_prefix_opposites(word)] if _prefix_opposites(word) in theirs else [o for o in theirs if _prefix_opposites(o) == word]):
            if word in theirs or other in mine:
                continue
            a, b = _bearer(claim, *match.span()), _bearer(best, *theirs[other].span())
            if a and b and not _same_bearer(a, b):
                continue
            return word, other, negated(claim, match) != negated(best, theirs[other])
    return None


_CONTRAST = re.compile(r",?\s*\b(?:but\s+not|rather\s+than|instead\s+of|as\s+opposed\s+to|not)\b", re.IGNORECASE)
_FROM_TO = re.compile(r"\bfrom\s+(?P<a>.+?)\s+(?:to|into)\s+(?P<b>.+?)(?=[,;.]|$)", re.IGNORECASE)
_TO = re.compile(r"\s(?:to|into)\s", re.IGNORECASE)
_CONTRAST_WORDS = frozenset("not but rather than instead opposed".split())
_PASSIVE = re.compile(r"\b(?:is|are|was|were|be|been|being)\s+\w+(?:ed|en)\s+by\b", re.IGNORECASE)
_DETERMINER = frozenset("the a an its their each every this that these those".split())


def _keys(text):
    """[(stem, token)] for the content tokens of `text` in order: function words dropped, a term reduced to its first PREFIX letters (numbers kept whole)."""
    tokens = re.findall(r"[a-z0-9]+(?:[.-][a-z0-9]+)*", text.lower())
    return [(t if t[0].isdigit() or "-" in t else t[:PREFIX], t) for t in tokens if (t[0].isdigit() or len(t) > 2) and t not in _FUNCTION_WORDS and t not in _CONTRAST_WORDS]


def _swapped(left_claim, right_claim, left_best, right_best):
    """True when a term on the left of the claim's pivot is on the right of the passage's and one on its right is on the passage's left: the two sides changed places."""
    lc, rc, lb, rb = ({k for k, _ in _keys(t)} for t in (left_claim, right_claim, left_best, right_best))
    return bool((lc - rc) & (rb - lb)) and bool((rc - lc) & (lb - rb))


_PHASE_NOUNS = ("time", "phase", "stage", "mode")


def _opposed_direction(term, support_terms):
    """Whether `term` is a word of change (increased, rose) whose opposite (decreased, fell) the passage uses."""
    up, down = ({next(iter(_terms(word)), word) for word in words} for words in (_UP, _DOWN))  # terms are stems ("increas")
    for side, other in ((up, down), (down, up)):
        if term in side:
            return bool(other & set(support_terms))
    return False


def _order_reversal(claim, best):
    """What the claim reverses in the passage sentence `best`, or "": the two sides of a contrast ("A, not B" / "A rather than B"), the ends of "from A to B", the clauses that carry the
    two words of an opposed pair (training/inference) or the agent and object of a verb ("the reward model scores the policy"). Bags of words cannot see any of these, since both sentences
    use the same terms. A passive sentence ("is scored by") has no reliable agent position, so the verb rule skips it."""
    contrast_claim, contrast_best = _CONTRAST.search(claim), _CONTRAST.search(best)
    if contrast_claim and contrast_best and _swapped(claim[:contrast_claim.start()], claim[contrast_claim.end():], best[:contrast_best.start()], best[contrast_best.end():]):
        return "the two sides of the contrast"
    span_claim, span_best = _FROM_TO.search(claim), _FROM_TO.search(best)
    if span_claim and span_best and _swapped(span_claim["a"], span_claim["b"], span_best["a"], span_best["b"]):
        return "the direction of the change (from/to)"
    to_claim, to_best = _TO.search(claim), _TO.search(best)
    if not (span_claim or span_best) and to_claim and to_best and _swapped(claim[:to_claim.start()], claim[to_claim.end():], best[:to_best.start()], best[to_best.end():]):
        return "what is turned into what (A to B)"
    claim_words, best_words = re.findall(r"[a-z]+", claim.lower()), re.findall(r"[a-z]+", best.lower())
    for a, b in ANTONYMS:
        if all(claim_words.count(w) == 1 and best_words.count(w) == 1 for w in (a, b)):
            claim_clauses, best_clauses = _CLAUSE_SPLIT.split(claim), _CLAUSE_SPLIT.split(best)
            if len(claim_clauses) < 2 or len(best_clauses) < 2:
                continue
            verb = _AUX.search(best_clauses[0])
            subject = {k for k, _ in _keys(best_clauses[0][:verb.start()])} if verb else set()

            def rest(clause, pair_word):
                return {k for k, _ in _keys(clause)} - subject - {a[:PREFIX], b[:PREFIX], pair_word[:PREFIX], *(w[:PREFIX] for w in _PHASE_NOUNS)}  # 'at inference time': the noun that names the phase belongs to the pair word
            home = {w: next((c for c in best_clauses if w in re.findall(r"[a-z]+", c.lower())), "") for w in (a, b)}
            for clause in claim_clauses:
                words = re.findall(r"[a-z]+", clause.lower())
                mine = [w for w in (a, b) if w in words]
                if len(mine) == 1:
                    other = b if mine[0] == a else a
                    own, swapped = rest(clause, mine[0]) & rest(home[mine[0]], mine[0]), rest(clause, mine[0]) & rest(home[other], other)
                    if len(swapped) > len(own):
                        return f"which clause says {a} and which says {b}"
    if _PASSIVE.search(claim) or _PASSIVE.search(best):
        return ""
    claim_keys, best_keys = _keys(claim), _keys(best)
    once = {k for k, _ in claim_keys if [c for c, _ in claim_keys].count(k) == 1 and [c for c, _ in best_keys].count(k) == 1}
    claim_tokens, best_tokens = re.findall(r"[a-z0-9]+(?:[.-][a-z0-9]+)*", claim.lower()), re.findall(r"[a-z0-9]+(?:[.-][a-z0-9]+)*", best.lower())

    def determined(tokens, key):
        """True when the token with stem `key` is followed by a determiner: '<verb> the <object>'."""
        return any(t[:PREFIX] == key[:PREFIX] and i + 1 < len(tokens) and tokens[i + 1] in _DETERMINER for i, t in enumerate(tokens))
    for index, (key, token) in enumerate(claim_keys):
        if key not in once:
            continue
        if not (determined(claim_tokens, key) and determined(best_tokens, key)):
            continue  # the verb rule needs "<agent> <verb> the <object>" in both sentences
        position = next(i for i, (k, _) in enumerate(best_keys) if k == key)
        before_claim, after_claim = {k for k, _ in claim_keys[:index]}, {k for k, _ in claim_keys[index + 1:]}
        before_best, after_best = {k for k, _ in best_keys[:position]}, {k for k, _ in best_keys[position + 1:]}
        if (before_claim - after_claim) & (after_best - before_best) and (after_claim - before_claim) & (before_best - after_best):
            return f"who does what ({token})"
    return ""


_UNIVERSAL = re.compile(r"\b(?:all|every|each|always|entirely|universally|whole)\b", re.IGNORECASE)
_COUNT_WORD = r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
_PARTIAL = re.compile(rf"\b(?:some|most|many|several|few|a\s+few|majority|minority|part\s+of|partly|partially|often|sometimes|usually|typically|mostly|certain|"
                      rf"{_COUNT_WORD}\s+(?:out\s+)?of\s+(?:the\s+|its\s+|their\s+)?{_COUNT_WORD})\b", re.IGNORECASE)


def _strengthened(claim, best):
    """(claim quantifier, passage quantifier) when the claim makes universal ("all", "every", "each", "always") what the passage sentence `best` states for part ("some", "most", "a few",
    "two of eight", "usually"), else None. Weakening ("all" in the passage, "some" in the claim) is fine; a universal word the passage itself uses is not a strengthening."""
    universal, partial = _UNIVERSAL.search(claim), _PARTIAL.search(best)
    if not universal or not partial or _PARTIAL.search(claim) or re.search(rf"\b{universal.group(0)}\b", best, re.IGNORECASE):
        return None
    return universal.group(0).lower(), partial.group(0).lower()


def _opposes(claim, sentences):
    """True when the passage sentence that shares the most content terms with the claim (at least three) differs in negation or in direction (up/down words)."""
    terms = _terms(claim)
    best = max(sentences, key=lambda sentence: len(terms & _terms(sentence)))
    if len(terms & _terms(best)) < 3:
        return False
    claim, best = without_comparators(claim), without_comparators(best)
    claim_list, best_list = re.findall(r"[a-z]+", claim.lower()), re.findall(r"[a-z]+", best.lower())
    direction = bool(_direction_clash(claim_list, best_list)) and not _other_compared_amount(claim, best)  # "more heads" against "fewer layers" opposes nothing (25 Dec 2026)
    return bool(_NEGATION.search(claim)) != bool(_NEGATION.search(best)) or direction or bool(_quantifier_clash(claim, best)) or bool(_universal_clash(claim, best))


def _registry():
    from backend.concepts.concept_registry import ConceptRegistry

    return list(ConceptRegistry().all())


def _registry_names():
    from backend.concepts.concept_registry import ConceptRegistry

    return [c.name for c in ConceptRegistry().all() if len(c.name) > 3]


# Comparisons (17 Dec 2026): "A is simpler than B", "A outperforms B", "A is closer to B than to C". A claim that names the same pair as the passage sentence, with the same comparison, but in the
# opposite roles says the opposite. Structural: the two arguments are aligned by their words (model names with digits included); no list of particular comparisons is involved.
_COMPARATIVE = re.compile(r"\b(?:(?P<be>is|are|was|were|be|being|remains?)\s+)?(?:(?P<degree>more|less)\s+(?P<base>[a-z]+)|(?P<er>[a-z]{2,}er)|(?P<irr>better|worse))(?P<mid>(?:\s+(?!than\b)[\w-]+){0,7}?)\s+than\b(?P<to>\s+to\b)?", re.IGNORECASE)
_BEATS = re.compile(r"\b(?P<verb>outperform|outperforms|outperformed|outperforming|beat|beats|beaten|exceed|exceeds|exceeded|surpass|surpasses|surpassed|underperform|underperforms|underperformed|trail|trails|trailed)\b", re.IGNORECASE)
_NOT_ER = frozenset("other either neither whether rather after over under number layer paper together however never ever per inner outer upper lower order water matter later".split())
_IRREGULAR = {"better": ("good", 1), "worse": ("good", -1)}
_ARG_STOP = frozenset("a an the its their our this that these those of in on at for by with and or than to as".split())
_ARG_END = re.compile(r"[,;:()]|\s(?:at|on|in|for|by|while|when|because|across|over|under|with|without|which|who|and|but)\s", re.IGNORECASE)


def _arg_key(text):
    text = re.sub(r"(?<=\S )A\b", "A_label", text)  # "summary A" names a side; the article "a" is not kept (19 Dec 2026)
    return frozenset(w for w in re.findall(r"[a-z0-9_]+(?:\.[0-9]+)?", text.lower()) if w not in _ARG_STOP)


def _comparison(sentence):
    """(left key, right key, comparison, sign) of the first comparison a sentence makes, or None. "more"/"-er"/"better"/outperform-verbs are +1, "less"/"worse"/"underperform" -1; a number right
    after "than" ("more than 8 heads") is a quantity, not a comparison of two things; "as ... as" is never one."""
    text = " ".join(sentence.split()).rstrip(".")
    match = _COMPARATIVE.search(text)
    if match and (match.group("er") or "").lower() in _NOT_ER:
        match = None
    if match:
        if (match.group("irr") or match.group("er") or "").lower() in _IRREGULAR:  # "better" also fits the "-er" form; it is the comparative of "good" (27 Dec 2026)
            kind, sign = _IRREGULAR[(match.group("irr") or match.group("er")).lower()]
        elif match.group("degree"):
            kind, sign = _stem(match.group("base").lower()), (1 if match.group("degree").lower() == "more" else -1)
        else:
            word = match.group("er").lower()
            kind, sign = _stem(word[:-3] + "y" if word.endswith("ier") else word[:-2]), 1  # "simpler" -> simple, "easier" -> easy
        after = text[match.end():]
        if re.match(r"\s*[\d$~≈]", after):
            return None  # "more than 8 heads": a quantity
        right = _ARG_END.split(" " + after.strip() + " ", maxsplit=1)[0]
        if match.group("to"):  # "A is closer (in quality) to B than to C": the pair is B and C
            inner = re.search(r"\bto\s+(.+)$", match.group("mid") or "", re.IGNORECASE)
            if not inner:
                return None
            left = inner.group(1)
            kind = kind + " to"
        else:
            if not match.group("be") and not match.group("irr") and kind != "good":
                return None  # "uses more heads than ...": not a comparison of the subject itself
            left = text[:match.start()]
        left = re.split(r"[,;:]|\b(?:that|which|because|while|when|whereas)\b", left)[-1]
        a, b = _arg_key(left), _arg_key(right)
        return (a, b, kind, sign) if a and b else None
    verb = _BEATS.search(text)
    if verb:
        left = re.split(r"[,;:]|\b(?:that|which|because|while|when|whereas)\b", text[:verb.start()])[-1]
        after_verb = text[verb.end():].strip()
        passive = re.search(r"\b(?:is|are|was|were|been|being)\s*$", left, re.IGNORECASE) and re.match(r"by\s", after_verb, re.IGNORECASE)
        if passive:  # "A is outperformed by B" says what "B outperforms A" says (19 Dec 2026)
            after_verb = after_verb[3:]
            left = re.sub(r"\s*\b(?:is|are|was|were|been|being)\s*$", "", left, flags=re.IGNORECASE)
        right = _ARG_END.split(" " + after_verb + " ", maxsplit=1)[0]
        a, b = _arg_key(left), _arg_key(right)
        if passive:
            a, b = b, a
        return (a, b, "outperform", -1 if verb.group("verb").lower().startswith(("under", "trail")) else 1) if a and b else None
    return None


def _same_argument(x, y):
    return bool(x and y) and (x == y or (len(x & y) >= max(1, min(len(x), len(y)) - 0) and (x <= y or y <= x)))


def _performance_comparison(sentence):
    """_comparison with "better/worse than" and the outperform verbs read as one comparison (27 Dec 2026): "performs worse than B" says what "underperforms B" says, the opposite of
    "outperforms B"."""
    found = _comparison(sentence)
    return (found[0], found[1], "outperform", found[3]) if found and found[2] == "good" else found


_CLAUSE_BREAK = re.compile(r"\s*(?:;|,?\s+but\s+|,?\s+while\s+|,?\s+whereas\s+|,?\s+although\s+|,\s+and\s+)\s*", re.IGNORECASE)
_COMPARISON_SCOPE = re.compile(r"\b(?:on|for|in|at)\s+(?:the\s+)?(?P<scope>[A-Za-z0-9][\w.\-]*(?:\s+[A-Z0-9][\w.\-]*)?)", re.IGNORECASE)


def _scoped_comparisons(sentence):
    """[(left, right, kind, sign, scope)] for every comparison of the sentence, one per clause, with the benchmark or setting it is made on ("on MMLU") (28 Dec 2026): "A outperforms
    B on code but underperforms it on MMLU" makes two, a clause with no subject taking the one before it and "it" or "them" the thing compared before."""
    found: list = []
    subject, compared = "", ""
    for clause in _CLAUSE_BREAK.split(" ".join(str(sentence).split()).rstrip(".")):
        if not clause:
            continue
        verb = _BEATS.search(clause) or _COMPARATIVE.search(clause)
        if verb and not clause[:verb.start()].strip() and subject:
            clause = f"{subject} {clause}"  # "... but underperforms it on MMLU": the subject is the first clause's
        if compared:
            clause = re.sub(r"\b(?:it|them)\b", compared, clause)
        comparison = _performance_comparison(clause)
        if not comparison:
            continue
        verb = _BEATS.search(clause) or _COMPARATIVE.search(clause)
        subject = clause[:verb.start()].strip() if verb else subject
        after = clause[verb.end():] if verb else clause
        compared = _ARG_END.split(" " + re.sub(r"^\s*than\b", "", after.strip()) + " ", maxsplit=1)[0].strip() or compared
        scope = frozenset(w.lower() for m in _COMPARISON_SCOPE.finditer(after) for w in re.findall(r"[A-Za-z0-9][\w.\-]*", m.group("scope")))
        found.append((*comparison, scope))
    return found


def _comparison_pairs(claim, best):
    """[(claim's comparison, passage's comparison)] that speak of the same scope: a scoped claim ("on MMLU") is read against the passage's comparison on that scope, else against an
    unscoped one; a comparison on another scope is never its evidence (28 Dec 2026)."""
    mine, theirs = _scoped_comparisons(claim), _scoped_comparisons(best)
    pairs = []
    for m in mine:
        scoped = [t for t in theirs if m[4] and t[4] and m[4] <= t[4]]
        pairs += [(m[:4], t[:4]) for t in (scoped or [t for t in theirs if not t[4] or not m[4]])]
    return pairs


def _same_comparison(claim, best):
    """True when claim and passage sentence compare the same two things the same way, the claim in "better/worse than" or outperform-verb wording: the comparison words then need not
    be repeated for the claim to be covered."""
    for mine, theirs in _comparison_pairs(claim, best):
        if mine[2] != "outperform" or theirs[2] != "outperform" or _same_argument(mine[0], mine[1]):
            continue
        if (_same_argument(mine[0], theirs[0]) and _same_argument(mine[1], theirs[1])) or (_same_argument(mine[0], theirs[1]) and _same_argument(mine[1], theirs[0])):
            return True
    return False


def _comparison_reversal(claim, best):
    """"A is more X than B" against "B is more X than A" (or "A is less X than B" against "A is more X than B"): a description of the clash, or "". Only a passage comparison on the
    claim's own scope is weighed (28 Dec 2026)."""
    for mine, theirs in _comparison_pairs(claim, best):
        if mine[2] != theirs[2]:
            continue
        (a, b, kind, sign), (c, d, _, other) = mine, theirs
        if _same_argument(a, c) and _same_argument(b, d) and not _same_argument(a, b):
            return "" if sign == other else f"the direction of the comparison ({kind})"
        if _same_argument(a, d) and _same_argument(b, c) and not _same_argument(a, b):
            return "" if sign != other else f"the two sides of the comparison ({kind}: {' '.join(sorted(a))} and {' '.join(sorted(b))})"
    return ""


# Proportions (17 Dec 2026): a claim's "half / most / all / a quarter / 28% of the X" is a share, and a passage sentence that counts a part of a whole of the same X ("selects 2 of 8 experts",
# "47B parameters ... 13B active parameters") states one. The share is an interval (a word such as "about" widens it, "more than" opens it) compared with the stated ratio: outside it is a
# contradiction, inside it is no objection. A universal ("all", "every", "each") over X where the passage only counts some X, or bounds it ("the previous W tokens"), is not supported.
_UNITS = {"k": 1e3, "m": 1e6, "b": 1e9, "t": 1e12}
_AMOUNT = rf"(?:\d+(?:\.\d+)?\s?[KMBT]?\b|{_WORD})"
_COUNTED_NOUN = re.compile(rf"(?<![\w.])(?P<n>{_AMOUNT})\s+(?P<rest>(?:(?!of\b|out\b)[a-z][a-z-]*\b\s*){{1,3}})", re.IGNORECASE)
_K_OF_N = re.compile(rf"(?<![\w.])(?P<k>{_AMOUNT})\s+(?:out\s+)?of\s+(?:the\s+)?(?P<n>{_AMOUNT})\s+(?P<rest>(?:[a-z][a-z-]*\b\s*){{1,3}})", re.IGNORECASE)
_K_OF_THEM = re.compile(rf"(?<![\w.])(?P<k>{_AMOUNT})\s+(?:out\s+)?of\s+(?:them|these|those|its|their)\b", re.IGNORECASE)
_SHARE = re.compile(r"\b(?P<mod>about|around|roughly|approximately|nearly|almost|over|more\s+than|less\s+than|fewer\s+than|under|at\s+least|at\s+most)?\s*"
                    r"(?P<q>all|every|each|most|half|(?:a|one)\s+(?:third|quarter|fourth|fifth|tenth)|two\s+thirds|three\s+quarters|the\s+majority|a\s+majority|a\s+minority|\d+(?:\.\d+)?\s*(?:%|percent))\s+"
                    r"(?:of\s+)?(?:the\s+|its\s+|their\s+|these\s+)?(?P<rest>(?:(?!of\b)[a-z][a-z-]*\b\s*){1,3})", re.IGNORECASE)
_SHARE_VALUES = {"half": 0.5, "third": 1 / 3, "quarter": 0.25, "fourth": 0.25, "fifth": 0.2, "tenth": 0.1, "two thirds": 2 / 3, "three quarters": 0.75}
SHARE_TOLERANCE, APPROXIMATE_TOLERANCE = 0.05, 0.1  # a stated share ("half") is read as within 5 points; "about half" within 10 more
_BOUNDED = re.compile(r"\b(?:the\s+)?(?:previous|last|first|next|preceding|following|nearest|top)\s+(?P<var>[A-Z]|\d+)\s+(?P<rest>(?:[a-z][a-z-]*\b\s*){1,2})")


def _amount(text):
    text = text.strip().lower().replace(" ", "")
    unit = _UNITS.get(text[-1]) if text and text[-1] in _UNITS and text[:-1].replace(".", "").isdigit() else None
    if unit:
        return float(text[:-1]) * unit
    return number_value(text)


def _noun_key(word):
    return _stem(word.lower().rstrip("s") if len(word) > 4 else word.lower())


_SKIP = frozenset("the a an its their these those for to in on at by and or with is are was were be".split())


def _count_keys(rest):
    """The keys of the (up to three) words after a count or quantifier, stopping at a function word: "active parameters during" -> {activ, paramet}. The counted thing is one of them."""
    keys = []
    for word in re.findall(r"[a-z][a-z-]*", rest.lower()):
        if word in _SKIP:
            break
        keys.append(_noun_key(word))
    return set(keys)


def _stated_ratios(sentence):
    """{noun key: (part, whole)} for the part-of-whole counts a sentence states: "2 of 8 experts", "2 of them" (the whole being its largest other count), or two counts of the same thing
    ("47B parameters ... only 13B active parameters")."""
    found: dict[str, tuple[float, float]] = {}
    for m in _K_OF_N.finditer(sentence):
        k, n = _amount(m.group("k")), _amount(m.group("n"))
        if k is not None and n and 0 <= k <= n:
            for key in _count_keys(m.group("rest")):
                found[key] = (k, n)
    counts = [(_amount(m.group("n")), _count_keys(m.group("rest"))) for m in _COUNTED_NOUN.finditer(sentence)]
    counts = [(v, keys) for v, keys in counts if v is not None and v > 0 and keys]
    for m in _K_OF_THEM.finditer(sentence):
        k = _amount(m.group("k"))
        if k is not None and counts:
            whole, keys = max(counts, key=lambda item: item[0])
            if whole > k:
                for key in keys:
                    found.setdefault(key, (k, whole))
    by_noun: dict[str, set[float]] = {}
    for value, keys in counts:
        for key in keys:
            by_noun.setdefault(key, set()).add(value)
    for key, values in by_noun.items():
        if len(values) >= 2 and key not in found:
            found[key] = (min(values), max(values))
    return found


def _share_interval(match):
    q, mod = " ".join(match.group("q").lower().split()), " ".join((match.group("mod") or "").lower().split())
    if q in ("all", "every", "each"):
        return (1.0, 1.0)
    if q in ("most", "the majority", "a majority"):
        return (0.5 + 1e-9, 1.0)
    if q == "a minority":
        return (0.0, 0.5 - 1e-9)
    digits = re.match(r"[\d.]+", q)
    value = float(digits.group(0)) / 100 if digits else _SHARE_VALUES[q.split(" ", 1)[1] if q.startswith(("a ", "one ")) else q]
    if mod in ("over", "more than", "at least"):
        return (value + (0 if mod == "at least" else 1e-9), 1.0)
    if mod in ("less than", "fewer than", "under", "at most"):
        return (0.0, value - (0 if mod == "at most" else 1e-9))
    width = SHARE_TOLERANCE + (APPROXIMATE_TOLERANCE if mod in ("about", "around", "roughly", "approximately") else 0.0)
    return (value - width, value) if mod in ("nearly", "almost") else (value - width, value + width)


def _proportion_clash(claim, best, held=None):
    """(verdict, reason) when a share the claim states disagrees with what the passage sentence `best` counts, else None: contradicted when the stated ratio lies outside the claim's
    interval; insufficient_evidence when the claim makes universal what the passage only counts (no whole given) or bounds ("the previous W tokens")."""
    ratios = _stated_ratios(best)
    universal_there = {key for m in _SHARE.finditer(best) if _share_interval(m) == (1.0, 1.0) for key in _count_keys(m.group("rest"))}
    for match in _SHARE.finditer(claim):
        keys, (low, high) = _count_keys(match.group("rest")), _share_interval(match)
        said = " ".join(match.group(0).split())
        known = next((ratios[key] for key in keys if key in ratios), None)
        if known:
            part, whole = known
            ratio = part / whole
            if not low - 1e-9 <= ratio <= high + 1e-9:
                return CONTRADICTED, f"says {said!r} where the passage sentence {best!r} counts {show_number(part)} of {show_number(whole)} ({ratio:.0%})"
            if held is not None:
                held.append(match.span())  # backed by the stated ratio: its words and digits need not recur in the passage
            continue
        if (low, high) == (1.0, 1.0) and not keys & universal_there:
            limited = next((m for pattern in (_COUNTED_NOUN, _BOUNDED) for m in pattern.finditer(best) if keys & _count_keys(m.group("rest"))), None)
            if limited:
                return INSUFFICIENT, f"says {said!r} where the passage sentence {best!r} speaks of {' '.join(limited.group(0).split())} only"
    return None


# Preferences and scoped comparatives (18 Dec 2026): "annotators preferred A over B" against "annotators preferred B over A", "performance is lower on short inputs than on long inputs" against the same
# sentence with the sides swapped. The sides are aligned by their words, as for _comparison; nothing is listed but the verbs and degree words that give the direction.
_PREFER = re.compile(r"\b(?:(?P<active>prefer|prefers|preferred|favou?r|favou?rs|favou?red|chose|chooses|choose|selected|selects|picked|picks)\s+(?P<a>[^,;.]+?)\s+(?:over|to|instead\s+of|rather\s+than|above)\s+(?P<b>[^,;.]+?)|(?P<c>[^,;.]+?)\s+(?:is|are|was|were)\s+(?:preferred|favou?red|chosen|selected)\s+(?:over|to|above)\s+(?P<d>[^,;.]+?))(?=[,;.]|\s+(?:by|in|on|for|when|because|while|with|across)\b|$)", re.IGNORECASE)
_SCOPED = re.compile(r"\b(?P<word>higher|lower|better|worse|larger|smaller|greater|bigger|weaker|stronger|faster|slower|more\s+\w+|less\s+\w+)\s+(?:\w+\s+)?(?:on|for|in|at|with|when\s+\w+)\s+(?P<a>[^,;.]+?)\s+than\s+(?:(?:on|for|in|at|with)\s+)?(?P<b>[^,;.]+?)(?=[,;.]|$)", re.IGNORECASE)
_OFTEN = re.compile(r"\b(?:prefer|prefers|preferred|favou?r|favou?rs|favou?red|chose|chooses|choose|selected|selects|picked|picks)\s+(?P<a>[^,;.]+?)\s+(?P<deg>more|less)\s+(?:often|frequently)\s+than\s+(?P<b>[^,;.]+?)(?=[,;.]|\s+(?:by|in|on|for|when|because|while|with|across)\b|$)", re.IGNORECASE)
_HIGH_WORDS = frozenset("higher better larger greater bigger stronger faster".split())
_LOW_WORDS = frozenset("lower worse smaller weaker slower".split())


def _sides(sentence):
    """(winner key, loser key, kind) of the first preference or scoped comparison of `sentence` (the favoured or higher side first), or None."""
    text = " ".join(sentence.split())
    found = _PREFER.search(text)
    if found:
        a, b = (found.group("a"), found.group("b")) if found.group("active") else (found.group("c"), found.group("d"))
        a, b = _arg_key(a), _arg_key(b)
        return (a, b, "preference") if a and b else None
    found = _OFTEN.search(text)
    if found:  # "raters chose A more often than B" prefers A (19 Dec 2026)
        a, b = _arg_key(found.group("a")), _arg_key(found.group("b"))
        if a and b:
            return (a, b, "preference") if found.group("deg").lower() == "more" else (b, a, "preference")
    found = _SCOPED.search(text)
    if found:
        word = found.group("word").lower().split()
        sign = 1 if word[0] in _HIGH_WORDS or word[0] == "more" else -1 if word[0] in _LOW_WORDS or word[0] == "less" else 0
        a, b = _arg_key(found.group("a")), _arg_key(found.group("b"))
        if sign and a and b:
            return (a, b, "degree") if sign > 0 else (b, a, "degree")
    return None


def _preference_reversal(claim, best):
    """The description of a preference or scoped comparison the claim states with the two sides swapped from `best`, or ""."""
    mine, theirs = _sides(claim), _sides(best)
    if not mine or not theirs or mine[2] != theirs[2]:
        return ""
    (a, b, kind), (c, d, _) = mine, theirs
    if _same_argument(a, d) and _same_argument(b, c) and not _same_argument(a, b):
        return f"which side is {'preferred' if kind == 'preference' else 'higher'} ({' '.join(sorted(a))} against {' '.join(sorted(b))})"
    return ""


_QUANTITY_COMPARISON = re.compile(r"^(?P<a>.+?)\s+(?P<verb>[a-z]+)\s+(?P<dir>more|fewer|less)\s+(?P<noun>[a-z][a-z-]*(?:\s+[a-z][a-z-]*)?)\s+than\s+(?P<b>.+?)$", re.IGNORECASE)


def _quantity_comparison(sentence):
    """(left key, right key, verb, noun, sign) of "A uses more layers than B" (+1) or "A uses fewer layers than B" (-1), or None (28 Dec 2026): _comparison reads only "A is more X
    than B", so this form had no sides to mirror."""
    match = _QUANTITY_COMPARISON.match(" ".join(str(sentence).split()).rstrip("."))
    if not match:
        return None
    a, b = _arg_key(match.group("a")), _arg_key(_ARG_END.split(" " + match.group("b") + " ", maxsplit=1)[0])
    noun = " ".join(_noun_key(w) for w in match.group("noun").split())
    return (a, b, _stem(match.group("verb").lower()), noun, 1 if match.group("dir").lower() == "more" else -1) if a and b else None


def _other_compared_amount(claim, best):
    """True when the claim and `best` each compare an amount ("uses more heads than", "has fewer layers than") and the amounts are of different things (heads, layers): an
    up word in one and a down word in the other then oppose nothing."""
    mine, theirs = _quantity_comparison(claim), _quantity_comparison(best)
    if not (mine and theirs):
        return False
    return mine[3] != theirs[3] and not all(_same_word(a, b) for a, b in zip(mine[3].split(), theirs[3].split()))


def _mirrored_quantity(claim, best):
    """True when "A uses more X than B" restates "B uses fewer X than A": the sides swapped and the direction turned say the same thing."""
    mine, theirs = _quantity_comparison(claim), _quantity_comparison(best)
    return bool(mine and theirs and mine[2:4] == theirs[2:4] and mine[4] != theirs[4] and _same_argument(mine[0], theirs[1]) and _same_argument(mine[1], theirs[0])
                and not _same_argument(mine[0], mine[1]))


def _quantity_reversal(claim, best):
    """"A uses more X than B" against "B uses more X than A" or "A uses fewer X than B": a description of the clash, or ""."""
    mine, theirs = _quantity_comparison(claim), _quantity_comparison(best)
    if not (mine and theirs and mine[2:4] == theirs[2:4]) or _same_argument(mine[0], mine[1]):
        return ""
    if _same_argument(mine[0], theirs[1]) and _same_argument(mine[1], theirs[0]) and mine[4] == theirs[4]:
        return f"the two sides of the comparison ({mine[3]})"
    if _same_argument(mine[0], theirs[0]) and _same_argument(mine[1], theirs[1]) and mine[4] != theirs[4]:
        return f"the direction of the comparison ({mine[3]})"
    return ""


def _mirrored_antonyms(claim, best, clash):
    """True when "A is larger than B" restates "B is smaller than A" (25 Dec 2026): the two comparisons swap their sides and use the two words of the antonym pair `clash`
    ("larger/smaller"), one in each, the same way round. Opposite words with the same sides, or comparisons of different things, are not a restatement."""
    words = [w.strip().lower() for w in str(clash).split("/")]
    mine, theirs = _comparison(claim), _comparison(best)
    if len(words) != 2 or not (mine and theirs) or (mine[2] == theirs[2]) == (mine[3] == theirs[3]):
        return False  # antonyms ("larger" / "smaller") or one word's two degrees ("better" / "worse", "more" / "less efficient"), one in each sentence
    said = lambda sentence, word: re.search(rf"\b{re.escape(word)}\b", sentence, re.IGNORECASE)  # noqa: E731
    if not ((said(claim, words[0]) and said(best, words[1])) or (said(claim, words[1]) and said(best, words[0]))):
        return False
    return _same_argument(mine[0], theirs[1]) and _same_argument(mine[1], theirs[0]) and not _same_argument(mine[0], mine[1])


def _other_attribute(claim, best):
    """(claim's comparative, passage's) when both compare the same two things, either way round, by different attributes that are neither one word, synonyms nor antonyms
    ("A is larger than B" against "B is slower than A"): neither confirms the other (25 Dec 2026). None otherwise."""
    if not (re.search(r"\bthan\b", claim, re.IGNORECASE) and re.search(r"\bthan\b", best, re.IGNORECASE)):
        return None  # "outperforms", "surpasses": a verb of comparison, which the direction rules read
    mine, theirs = _comparison(claim), _comparison(best)
    if not (mine and theirs) or mine[2] == theirs[2] or _same_word(mine[2], theirs[2]) or _same_argument(mine[0], mine[1]):
        return None
    if not ((_same_argument(mine[0], theirs[0]) and _same_argument(mine[1], theirs[1])) or (_same_argument(mine[0], theirs[1]) and _same_argument(mine[1], theirs[0]))):
        return None
    words = lambda sentence: {w.lower() for w in re.findall(r"[A-Za-z]+", sentence)}  # noqa: E731
    if any((a in words(claim) and b in words(best)) or (b in words(claim) and a in words(best)) for a, b in ANTONYMS):
        return None
    return mine[2], theirs[2]


def _same_sides(claim, best):
    """True when the claim and `best` give the same winner and loser (a mirrored wording of one preference or scoped comparison)."""
    mine, theirs = _sides(claim), _sides(best)
    return bool(mine and theirs and mine[2] == theirs[2] and _same_argument(mine[0], theirs[0]) and _same_argument(mine[1], theirs[1]) and not _same_argument(mine[0], mine[1]))


# Temporal and training-phase order (18 Dec 2026): "trained first with supervised learning and then with RL" against the same sentence with the two phases swapped, "A before B" against "B before A", "A
# followed by B" against "B followed by A". The earlier and the later step are read from the connective and aligned by their words; the opposed-pair rule of _order_reversal needs known antonyms and
# a two-clause sentence, so it never sees these.
_THEN = re.compile(r"\bfirst\b[,\s]+(?:(?:with|using|on|by|via|through)\s+)?(?P<a>[^,;.]+?)[,\s]+(?:and\s+)?(?:then|afterwards?|next|later|subsequently)\b[,\s]+(?:(?:with|using|on|by|via|through)\s+)?(?P<b>[^,;.]+?)(?=[,;.]|$)", re.IGNORECASE)
_THEN_ONLY = re.compile(r"(?P<a>[^,;.]+?)[,\s]+(?:and\s+)?then\s+(?:(?:with|using|on|by|via|through)\s+)?(?P<b>[^,;.]+?)(?=[,;.]|$)", re.IGNORECASE)
_FOLLOWED = re.compile(r"(?P<a>[^,;.]+?)\s+(?:is|are|was|were)?\s*followed\s+by\s+(?P<b>[^,;.]+?)(?=[,;.]|$)", re.IGNORECASE)
_BEFORE_AFTER = re.compile(r"(?P<a>[^,;.]+?)\s+(?P<word>before|prior\s+to|after)\s+(?P<b>[^,;.]+?)(?=[,;.]|$)", re.IGNORECASE)
_PRECEDES = re.compile(r"(?P<a>[^,;.]+?)\s+(?P<word>precedes|preceded|follows|followed|succeeds|succeeded)\s+(?!by\b)(?P<b>[^,;.]+?)(?=[,;.]|$)", re.IGNORECASE)
_STEP_VERB = re.compile(r"\s+(?:comes?|occurs?|happens?|is|are|was|were|runs?|goes|takes\s+place|is\s+(?:done|performed|applied|run))\s*$", re.IGNORECASE)
_STEP_DROP = re.compile(r"^(?:(?:is|are|was|were|be|been|being|has|have|had|first|then|also|initially|finally)\s+)+", re.IGNORECASE)


def _steps(sentence):
    """(earlier key, later key) of the first ordering a sentence states with "first ... then", "then", "followed by", "before" or "after", or None. The subject and verb before the first step are kept out of
    its key by taking only the words the two steps do not share."""
    text = " ".join(sentence.split()).rstrip(".")
    for pattern in (_THEN, _FOLLOWED, _THEN_ONLY, _PRECEDES, _BEFORE_AFTER):
        found = pattern.search(text)
        if not found:
            continue
        a, b = found.group("a"), found.group("b")
        if pattern in (_BEFORE_AFTER, _PRECEDES):
            a = _STEP_VERB.sub("", a)  # "supervised learning comes before RL": the step is supervised learning
        if pattern is _PRECEDES and found.group("word").lower().startswith(("follow", "succeed")):
            a, b = b, a  # "A follows B": B is earlier
        if pattern is _BEFORE_AFTER:
            if found.group("word").lower() == "after":
                a, b = b, a
            if re.match(r"\s*(?:the\s+)?(?:\d|\w+\s+(?:epoch|step|day|hour)s?\b)", b, re.IGNORECASE):
                return None  # "after 3 epochs": a time, not a step
        left, right = _arg_key(a), _arg_key(b)
        if pattern not in (_FOLLOWED, _BEFORE_AFTER, _PRECEDES):
            left = left - right
            right = right
        if left and right and not _same_argument(left, right):
            return left, right
    return None


def _sequence_reversal(claim, best):
    """The description of an ordering the claim states in the opposite direction from `best`, or ""."""
    mine, theirs = _steps(claim), _steps(best)
    if not mine or not theirs:
        return ""
    (a, b), (c, d) = mine, theirs
    if _contained(a, d) and _contained(b, c) and not (_contained(a, c) and _contained(b, d)):
        return f"which step comes first ({' '.join(sorted(a))} and {' '.join(sorted(b))})"
    return ""


def _contained(x, y):
    """The key words of the shorter step are all in the longer one."""
    return bool(x and y) and (x <= y or y <= x or len(x & y) >= max(1, min(len(x), len(y)) - 1) and len(x & y) / min(len(x), len(y)) >= 0.75)


def _without_order_words(terms):
    return {t for t in terms if not t.startswith(("follow", "preced", "succe", "come", "befor", "after", "prior"))}


def _same_steps(claim, best):
    """True when the claim and `best` order the same two steps the same way (\"B after A\" for \"A before B\"): the mirrored wording of one ordering, not a clash between before and after."""
    mine, theirs = _steps(claim), _steps(best)
    return bool(mine and theirs and _contained(mine[0], theirs[0]) and _contained(mine[1], theirs[1]) and not _contained(mine[0], mine[1]))


# Relational antonyms (18 Dec 2026): "performance is independent of model size" against "performance scales with model size", "the gains disappear" against "the gains appear". Each pair is two
# relations the same pair of things cannot both stand in; a claim that uses one where the passage sentence uses the other, and does not also use the passage's, contradicts it. Negation is compared
# before this rule runs, so "does not scale with" against "scales with" is already a polarity clash.
_RELATIONS = (
    (r"independent\s+of|unaffected\s+by|unrelated\s+to|insensitive\s+to|does\s+not\s+depend\s+on", r"scales?\s+with|depends?\s+on|dependent\s+on|proportional\s+to|grows?\s+with|varies\s+with|sensitive\s+to|affected\s+by|correlates?\s+with"),
    (r"appears?|emerges?|arises?|shows?\s+up", r"disappears?|vanish(?:es)?|goes?\s+away|fades?"),
    (r"converges?|converged", r"diverges?|diverged"),
    (r"enables?|enabled|allows?|allowed", r"disables?|disabled|forbids?|forbade|blocks?"),
    (r"includes?|included|contains?", r"excludes?|excluded|omits?|omitted|lacks?"),
    (r"accepts?|accepted|approves?", r"rejects?|rejected|refuses?|refused"),
    (r"shared|tied", r"separate|untied|independent\s+per"),
    (r"frozen", r"trainable|unfrozen|updated"),
    (r"symmetric", r"asymmetric"),
    (r"deterministic", r"stochastic"),
    (r"online", r"offline"),
    (r"supervised", r"unsupervised|self-supervised"),
    (r"generali[sz]es?|transfers?", r"overfits?|memori[sz]es?"),
)
_RELATION_PATTERNS = tuple((re.compile(rf"\b(?:{a})\b", re.IGNORECASE), re.compile(rf"\b(?:{b})\b", re.IGNORECASE)) for a, b in _RELATIONS)


def _relation_clash(claim, best):
    """"a/b" naming the opposed relations when the claim uses one of a pair where `best` uses the other (and neither uses both), or ""."""
    for index, (left, right) in enumerate(_RELATION_PATTERNS):
        in_claim = (bool(left.search(claim)), bool(right.search(claim)))
        in_best = (bool(left.search(best)), bool(right.search(best)))
        if in_claim in ((True, False), (False, True)) and in_best in ((True, False), (False, True)) and in_claim != in_best:
            return f"{_RELATIONS[index][0].split('|')[0]}/{_RELATIONS[index][1].split('|')[0]}".replace("\\s+", " ").replace("?", "").replace("(", "").replace(")", "")
    return ""


# Qualified values (18 Dec 2026): "7B parameters in total" against "7B active parameters but 47B in total". A number is bound to the qualifier written beside it ("active", "total", "per token", "peak"); a claim
# that gives a value a qualifier the passage gives only to another value, and the passage gives that qualifier to a different number, misstates which figure is which.
_QUALIFIERS = {"active": "active", "activated": "active", "total": "total", "overall": "total", "sparse": "total", "dense": "dense", "trainable": "trainable", "effective": "effective",
               "peak": "peak", "average": "average", "mean": "average", "maximum": "maximum", "max": "maximum", "minimum": "minimum", "min": "minimum", "shared": "shared", "per-token": "per token"}
_QUALIFIER_WORDS = re.compile(r"\b(?:" + "|".join(sorted((re.escape(w) for w in _QUALIFIERS), key=len, reverse=True)) + r")\b|\bper\s+[a-z]+\b|\bin\s+total\b", re.IGNORECASE)


def _other_qualifier(value, claim, stated, sentence):
    """Whether a claimed value and a stated one carry different qualifiers (total, active, trainable...): both are qualified and they share none, so they measure different things. A count
    qualified as a part of the whole (13B active, 12B trainable parameters) against one with no qualifier ("Mixtral has 47B parameters") is a different measure too (24 Dec 2026): the bare
    figure may be the total, so it neither confirms nor rules out the part, either way round."""
    mine = set().union(*[found for v, found in _qualified_values(claim) if v == value])
    theirs = set().union(*[found for v, found in _qualified_values(sentence) if v == stated])
    if bool(mine) != bool(theirs):
        return bool((mine or theirs) & _PART_QUALIFIERS)
    return bool(mine and theirs and not mine & theirs)


_PART_QUALIFIERS = {"active", "trainable", "per token", "shared"}  # qualifiers that count a part of a whole, which a bare count may not be


def _qualified_values(sentence):
    """[(value, qualifier set)]: each number of the sentence with the qualifiers written between it and the next number ("7B active parameters but" -> active; "47B in total" -> total)."""
    matches = [m for m in _NUMBER.finditer(sentence) if _value(m) is not None]
    result = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(sentence)
        segment = sentence[match.end():min(end, match.end() + 60)]
        segment = re.split(r"\b(?:but|while|whereas|and)\b|[;,.]", segment, maxsplit=1)[0] if not re.match(r"\s*\w+(?:\s+\w+){0,3}\s+(?:in\s+total|overall)", segment) else segment
        found = set()
        for q in _QUALIFIER_WORDS.finditer(segment):
            word = " ".join(q.group(0).lower().split())
            found.add("total" if word == "in total" else _QUALIFIERS.get(word, word))
        result.append((_value(match), found))
    return result


def _qualified_value_clash(claim, best):
    """A description when the claim binds a number to a qualifier the passage sentence gives that number never, while it gives the qualifier to another number, or "". """
    mine, theirs = _qualified_values(claim), _qualified_values(best)
    for value, qualifiers in mine:
        for qualifier in qualifiers:
            there = [(v, q) for v, q in theirs if abs(v - value) <= abs(value) * 1e-9]
            if not there or any(qualifier in q for _, q in there):
                continue
            if any(qualifier in q and abs(v - value) > abs(value) * 1e-9 for v, q in theirs) and any(q for _, q in there):
                other = next(v for v, q in theirs if qualifier in q)
                return f"{show_number(value)} is not the {qualifier} figure ({show_number(other)} is)"
    return ""


def _qualified_backed(claim, sentence):
    """True when every qualified number of the claim ("47B ... in total") is a number of `sentence` with the same qualifier: the sentence states it, so its other, differently qualified figures are no conflict."""
    mine, theirs = _qualified_values(claim), _qualified_values(sentence)
    qualified = [(v, q) for v, q in mine if q]
    return bool(qualified) and all(any(abs(v - w) <= abs(v) * 1e-9 and q & r for w, r in theirs) for v, q in qualified) and _bounds_agree(claim, sentence)


def _bounds_agree(claim, sentence):
    """False when the sentence states a number of the claim with a bound that does not back the claim's (23 Dec 2026): "at least 2 experts per token" neither confirms nor rules out "at most 2", and "more than 2" rules it out,
    so the same number with the same qualifier is no backing."""
    stated = [q for q, _ in _quantities(sentence)]
    for kind, value, relation, approximate, _ in (q for q, _ in _quantities(claim)):
        same = [q for q in stated if q[0] == kind and abs(q[1] - value) <= abs(value) * 1e-9]
        if same and not any(compare_quantities((value, relation, approximate), (q[1], q[2])) == "supports" for q in same):
            return False
    return True


# Quantifiers against exact counts (18 Dec 2026): "most experts are active" against "only two experts are active" (or "2 of 8 experts"). A claim that most, nearly all or the majority of X do something, where the
# passage sentence counts only a few (only/just N, or N of M with N at most half of M), says the opposite of a count; and a claim that only a few X do it where the sentence says most or counts N of M above
# three quarters does too. The counted noun must be the same.
_MANY = re.compile(r"\b(?:most|the\s+majority\s+of|a\s+majority\s+of|nearly\s+all|almost\s+all|the\s+bulk\s+of|the\s+vast\s+majority\s+of)\s+(?:of\s+(?:the\s+)?)?(?P<noun>[a-z][a-z-]*)", re.IGNORECASE)
_FEW = re.compile(r"\b(?:only|just|merely)\s+(?:(?:a\s+)?(?:few|handful|small\s+number)\s+(?:of\s+)?(?:the\s+)?|(?P<n>\d+|" + _COUNT_WORD + r")\s+)(?:of\s+(?:the\s+)?)?(?P<noun>[a-z][a-z-]*)|\b(?:a\s+few|few|a\s+handful\s+of|a\s+minority\s+of|a\s+small\s+(?:number|fraction)\s+of)\s+(?:of\s+(?:the\s+)?)?(?P<noun2>[a-z][a-z-]*)", re.IGNORECASE)
_SMALL_OF = re.compile(rf"\b(?P<k>{_COUNT_WORD})\s+(?:out\s+)?of\s+(?:the\s+)?(?P<n>{_COUNT_WORD})\s+(?P<noun>[a-z][a-z-]*)", re.IGNORECASE)
_FEW_NUMBER = 3  # "only two experts": a count of this size or less is "a few"


def _count(word):
    word = word.lower()
    return int(word) if word.isdigit() else _NUMBER_WORDS.get(word)


def _few_of(sentence):
    """{noun key: True/False} for what `sentence` says about how many of a noun: True when it counts few of them, False when it counts most (N of M above three quarters, "most"), absent otherwise."""
    said = {}
    for match in _FEW.finditer(sentence):
        noun = match.group("noun") or match.group("noun2")
        count = _count(match.group("n")) if match.group("n") else None
        if noun and (count is None or count <= _FEW_NUMBER):
            said[_noun_key(noun)] = True
    for match in _SMALL_OF.finditer(sentence):
        k, n = _count(match.group("k")), _count(match.group("n"))
        if k is not None and n and n >= k:
            if k / n <= 0.5:
                said.setdefault(_noun_key(match.group("noun")), True)
            elif k / n >= 0.75:
                said.setdefault(_noun_key(match.group("noun")), False)
    for match in _MANY.finditer(sentence):
        said[_noun_key(match.group("noun"))] = False
    return said


# Universal against restrictive "only" (23 Dec 2026): "All layers are updated" against "Only the last layer is updated", "Both models are trained" against "Only the larger model is trained". The noun must be the same, and
# "only" must pick one of them out ("only the/one/a single X"): "only uses 13B active parameters" (merely) restricts nothing.
_VERB_AFTER = r"(?=\s+(?:is|are|was|were|gets?|receives?|has|have|can|will|remains?|stays?)\b)"
_UNIVERSAL_NOUN = re.compile(r"\b(?P<q>all|every|each|both)\s+(?:of\s+)?(?:the\s+)?(?:[\w-]+\s+)?(?P<noun>[\w-]+)" + _VERB_AFTER, re.IGNORECASE)
_ONLY_THE = re.compile(r"\bonly\s+(?:the|one|a\s+single)\s+(?:of\s+the\s+)?(?P<mod>(?:[\w-]+\s+){0,3}?)(?P<noun>[\w-]+)" + _VERB_AFTER, re.IGNORECASE)


def _universal_clash(claim, best):
    """(claim's words, passage's words) when the claim says all/every/both of a noun and `best` restricts the same noun with "only the ...", and the claim itself does not; else None."""
    restricted = {_noun_key(m.group("noun")): m.group(0) for m in _ONLY_THE.finditer(best)}
    stated = {_noun_key(m.group("noun")) for m in _UNIVERSAL_NOUN.finditer(best)}
    for match in _UNIVERSAL_NOUN.finditer(claim):
        key = _noun_key(match.group("noun"))
        if key in restricted and key not in stated and not re.search(r"\bonly\b", claim, re.IGNORECASE):
            return (f"{match.group('q').lower()} {match.group('noun')}", restricted[key])
    return None


# "only X" against "X and Y" (26 Dec 2026): "The method is only evaluated on summarization." against "The method is evaluated on summarization and dialogue." The claim restricts a verb's object to one item that
# the passage sentence lists with others after the same preposition and the same verb. A passage naming X alone neither confirms nor rules out "only X", and "only two experts" (a count) is left to the quantity rules.
_ONLY_OBJECT = re.compile(r"\b(?:only\s+(?P<verb1>[a-z]+(?:ed|en)|[a-z]{3,}s)|(?P<verb2>[a-z]+(?:ed|en)|[a-z]{3,}s)\s+only)\s+(?:(?P<prep>on|with|to|for|in|from)\s+)?(?:the\s+)?(?P<obj>[a-z][\w-]*(?:\s+[a-z][\w-]*)?)\s*(?=[.;]|$)",
                          re.IGNORECASE)


def _only_list_clash(claim, best):
    """(claim's words, passage's list) when the claim says a verb applies "only" to one object that `best` lists with others for the same verb and preposition; else None."""
    match = _ONLY_OBJECT.search(claim)
    if not match or re.search(r"\b(?:and|or)\b|,", match.group("obj")):
        return None
    verb, prep, obj = (match.group("verb1") or match.group("verb2")).lower(), (match.group("prep") or "").lower(), match.group("obj").lower()
    if not re.search(rf"\b{re.escape(verb[:max(5, len(verb) - 3)])}", best, re.IGNORECASE):
        return None
    words = obj.split()
    if not prep and (words[0] in _NUMBER_WORDS or words[0].isdigit() or words[0] in ("last", "first", "a", "an", "one", "few", "some")):
        return None  # "uses only two experts" is a count, "only the last layer" a position: not one item of a list (28 Dec 2026)
    lead = prep or rf"{re.escape(verb[:max(3, len(verb) - 2)])}\w*"  # "uses only English data" against "uses English and French data": the list is the verb's direct object (28 Dec 2026)
    for listed in re.finditer(rf"\b{lead}\s+(?P<list>[^.;]*?\b{re.escape(words[0])}\b[^.;]*|[^.;]*?\b{re.escape(words[0])}\b)", best, re.IGNORECASE):
        text = listed.group("list")
        if len(words) == 2 and not re.search(rf"\b{re.escape(obj)}\b", text, re.IGNORECASE):  # "only on English text" against "on English and French text" (27 Dec 2026): the head is shared
            shared = re.match(rf"(?P<items>.*?\b{re.escape(words[0])}\b.*?)\s+{re.escape(words[1])}\b", text, re.IGNORECASE)
            if not shared:
                continue
            text = ", ".join(item.strip() + " " + words[1] for item in re.split(r",\s*(?:and\s+|or\s+)?|\s+and\s+|\s+or\s+", shared.group("items")) if item.strip())
        items = [item.strip() for item in re.split(r",\s*(?:and\s+|or\s+)?|\s+and\s+", text) if item.strip()]
        if len(items) > 1 and any(re.search(rf"\b{re.escape(obj)}\b", item, re.IGNORECASE) for item in items) and not re.search(r"\bor\b", listed.group("list"), re.IGNORECASE):
            return " ".join(w for w in ("only", verb, prep, obj) if w), " ".join(w for w in (prep, listed.group("list").strip()) if w)
    return None


def _quantifier_clash(claim, best):
    """A description when the claim's "most / few" about a noun is the opposite of what `best` says about the same noun, or ""."""
    mine, theirs = _few_of(claim), _few_of(best)
    for noun, few in mine.items():
        if noun in theirs and theirs[noun] != few:
            return f"{'few' if few else 'most'} of the {noun} where the passage says {'most' if few else 'few'}"
    return ""
