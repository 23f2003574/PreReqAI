"""The learner's confirmed custom concepts: a small local, versioned JSON file read by concept detection.

`{"format": "prereqai-custom-concepts", "schema_version": 1, "concepts": [{"name", "aliases", "definition", "confirmed_on"}]}` at PREREQAI_CUSTOM_CONCEPTS, or custom_concepts.json in the profile
directory (PREREQAI_PROFILE_DIR); with neither set there is no store and nothing custom is detected. A concept is added only by an explicit request from the learner (the API, the page or the
command line), never from a candidate list. Writes are atomic and exclusive across processes; a file that cannot be used is reported and left unchanged, and detection then uses the registry only.
A custom concept is detected by its name and aliases like any other and has no quiz questions of its own. It has prerequisites only the learner confirmed from a quoted sentence of a paper
(`prerequisites`: [{name, quote, page_number, section, confirmed_on, verified, verified_session}], each a registry concept or subject the planner has study hours for): a proposal that is not confirmed never enters a plan.
An edge is `verified` only when its quote was checked as an exact sentence of a paper (a session id given when it was confirmed, or verify_prerequisite later; the page is checked too). An edge confirmed without a
paper, or read from a store written before verification existed, is stored as unverified: it is listed and can be verified later, but confirmed_rules() leaves it out, so no plan is built on it."""
import json
import os
import re
import threading
from pathlib import Path

from backend.filelock import locked, replace_file

FORMAT, SCHEMA_VERSION = "prereqai-custom-concepts", 2  # 2 adds per-concept confirmed prerequisites; version 1 files are read as having none and rewritten as 2 on the next change
MAX_PREREQUISITES = 20
ENV = "PREREQAI_CUSTOM_CONCEPTS"
MAX_CONCEPTS, MAX_NAME = 500, 80
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9 \-/']{2,79}")
_cache: dict = {}
_guard = threading.Lock()


class CustomConceptError(ValueError):
    pass


def store_path():
    from backend import principal

    explicit = os.environ.get(ENV, "").strip()
    if explicit:
        path = Path(explicit)
        return principal.namespaced(path.parent) / path.name if principal.current() else path  # a named principal's custom concepts are its own
    directory = os.environ.get("PREREQAI_PROFILE_DIR", "").strip()
    return principal.namespaced(Path(directory)) / "custom_concepts.json" if directory else None


def _validate(raw):
    try:
        data = json.loads(raw)
    except ValueError as error:
        raise CustomConceptError(f"it is not valid JSON ({error})") from None
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise CustomConceptError(f"it is not a custom concept store (format {FORMAT!r})")
    version = data.get("schema_version")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise CustomConceptError("its schema_version is missing or not a positive integer")
    if version > SCHEMA_VERSION:
        raise CustomConceptError(f"it was saved by a newer PreReqAI (version {version}; this one reads up to {SCHEMA_VERSION})")
    items, concepts = data.get("concepts", []), []
    if not isinstance(items, list) or len(items) > MAX_CONCEPTS:
        raise CustomConceptError(f"'concepts' must be a list of at most {MAX_CONCEPTS}")
    for item in items:
        if not (isinstance(item, dict) and isinstance(item.get("name"), str) and _NAME.fullmatch(item["name"].strip())):
            raise CustomConceptError("a concept has no valid name")
        aliases = item.get("aliases", [])
        if not (isinstance(aliases, list) and all(isinstance(a, str) and _NAME.fullmatch(a.strip()) for a in aliases)):
            raise CustomConceptError(f"the aliases of {item['name']!r} are not valid")
        needs = item.get("prerequisites", [])  # absent in a version 1 file
        if not (isinstance(needs, list) and len(needs) <= MAX_PREREQUISITES and all(isinstance(n, dict) and isinstance(n.get("name"), str) and n["name"].strip() for n in needs)):
            raise CustomConceptError(f"the prerequisites of {item['name']!r} are not valid")
        prerequisites = [{"name": n["name"].strip(), "quote": str(n.get("quote", ""))[:400], "page_number": n["page_number"] if isinstance(n.get("page_number"), int) and not isinstance(n.get("page_number"), bool) else None,
                          "section": str(n.get("section", ""))[:120], "confirmed_on": str(n.get("confirmed_on", "")),
                          "verified": n.get("verified") is True, "verified_session": str(n.get("verified_session", ""))[:80] if n.get("verified") is True else ""} for n in needs]
        concepts.append({"name": item["name"].strip(), "aliases": [a.strip() for a in aliases], "definition": str(item.get("definition", ""))[:500], "confirmed_on": str(item.get("confirmed_on", "")),
                         "prerequisites": prerequisites})
    return concepts


def load(path=None):
    """(concepts, problem): the confirmed concepts and "" for a readable or missing store; [] and why otherwise (never raises)."""
    path = path or store_path()
    if path is None or not Path(path).exists():
        return [], ""
    try:
        stamp = (Path(path).stat().st_mtime_ns, Path(path).stat().st_size)
        with _guard:
            if _cache.get(str(path), (None,))[0] == stamp:
                return _cache[str(path)][1], ""
        concepts = _validate(Path(path).read_bytes())
        with _guard:
            _cache[str(path)] = (stamp, concepts)
        return concepts, ""
    except CustomConceptError as error:
        return [], f"the custom concept store {path} was not used and was left unchanged: {error}"
    except OSError as error:
        return [], f"the custom concept store {path} could not be read ({getattr(error, 'strerror', None) or error})"


def _write(path, concepts):
    from datetime import datetime  # noqa: F401

    text = json.dumps({"format": FORMAT, "schema_version": SCHEMA_VERSION, "concepts": concepts}, indent=2) + "\n"
    _validate(text.encode("utf-8"))
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with open(temp, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        replace_file(temp, path)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def _registry_terms():
    from backend.concepts.concept_registry import ConceptRegistry

    return {term.lower() for concept in ConceptRegistry().all() for term in (concept.name, *concept.aliases)}


def add(name, aliases=(), definition="", today=None):
    """Confirm a concept. CustomConceptError when there is no store, the store cannot be used, the name or an alias is not valid, or one of them is already a registry or custom term."""
    path = store_path()
    if path is None:
        raise CustomConceptError(f"there is nowhere to keep it: set {ENV} or PREREQAI_PROFILE_DIR")
    name, aliases = " ".join(str(name).split()), [" ".join(str(a).split()) for a in aliases]
    for term in (name, *aliases):
        if not _NAME.fullmatch(term):
            raise CustomConceptError(f"{term!r} is not a valid concept name (3 to {MAX_NAME} letters, digits, spaces, hyphens)")
    with locked(path):
        concepts, problem = load(path)
        if problem:
            raise CustomConceptError(problem)
        taken = _registry_terms() | {t.lower() for c in concepts for t in (c["name"], *c["aliases"])}
        clash = next((t for t in (name, *aliases) if t.lower() in taken), None)
        if clash:
            raise CustomConceptError(f"{clash!r} is already a concept PreReqAI knows")
        if len(concepts) >= MAX_CONCEPTS:
            raise CustomConceptError(f"the store already holds {MAX_CONCEPTS} concepts")
        from datetime import date

        concepts = [*concepts, {"name": name, "aliases": aliases, "definition": str(definition)[:500], "confirmed_on": (today or date.today()).isoformat(), "prerequisites": []}]
        _write(path, concepts)
    return concepts[-1]


def remove(name):
    """Forget a confirmed concept; True when it existed."""
    path = store_path()
    if path is None:
        return False
    with locked(path):
        concepts, problem = load(path)
        if problem:
            raise CustomConceptError(problem)
        kept = [c for c in concepts if c["name"].lower() != str(name).strip().lower()]
        if len(kept) == len(concepts):
            return False
        _write(path, kept)
    return True


def _target(name):
    """(canonical name, problem): `name` as a registry concept or planner subject that has study hours, or why it cannot be a prerequisite."""
    from backend.concepts.concept_registry import ConceptRegistry
    from backend.prerequisites.prerequisite_graph import BASE_SUBJECTS
    from backend.resources.learning_resource_recommender import LearningResourceRecommender

    wanted = " ".join(str(name).split()).lower()
    canonical = next((c.name for c in ConceptRegistry().all() if wanted in {c.name.lower(), *(a.lower() for a in c.aliases)}), None) or next((b for b in BASE_SUBJECTS if b.lower() == wanted), None)
    if canonical is None:
        return None, f"{name!r} is not a concept or subject PreReqAI knows (a prerequisite must be one it has study material for)"
    if LearningResourceRecommender.for_concept(canonical) is None:
        return None, f"PreReqAI has no study hours for {canonical!r}, so it cannot be scheduled as a prerequisite"
    return canonical, ""


def _norm(text):
    return " ".join(str(text).replace("\u00ad", "").split())


def _target_terms(target):
    """The names a prerequisite goes by in a paper: its canonical name and, for a registry concept, its aliases."""
    from backend.concepts.concept_registry import ConceptRegistry

    concept = next((c for c in ConceptRegistry().all() if c.name == target), None)
    return [target, *(concept.aliases if concept else ())]


def _names_both(sentence, concept_terms, target_terms):
    """True when `sentence` names the custom concept (its name or an alias) and the prerequisite (its name or an alias) as whole words, singular or plural, in any order: a sentence that says something about neither, or
    only about one of them, does not support that one needs the other."""
    from backend.concepts.custom_prerequisites import _mentions

    return bool(_mentions(sentence, {t: t for t in concept_terms if t})) and bool(_mentions(sentence, {t: t for t in target_terms if t}))


def verify_quote(paper, quote, page_number=None, concept_terms=None, target_terms=None):
    """(page_number, section) of the paper sentence `quote` is, word for word (whitespace aside); CustomConceptError when it is empty, is not a whole sentence of a body paragraph, or is not on the page given. The
    sentence must also occur in the text of the page it is attributed to, so the attribution is checked, not trusted. With `concept_terms` and `target_terms` (the names of the custom concept and of its prerequisite) the sentence must
    also name both: a sentence that merely occurs somewhere in the paper does not show that the one needs the other."""
    from backend.sentences import split_sentences

    wanted = _norm(quote)
    if len(wanted) < 12:
        raise CustomConceptError("the quote must be the sentence of the paper that states the prerequisite")
    pages = {page.page_number: _norm(page.text) for page in getattr(paper, "pages", []) or []}
    for paragraph in getattr(paper, "paragraphs", []) or []:
        if page_number is not None and paragraph.page_number != page_number:
            continue
        for sentence in split_sentences(_norm(paragraph.content or "")):
            if _norm(sentence) == wanted and (not pages or wanted in pages.get(paragraph.page_number, "")):
                if concept_terms is not None and not _names_both(wanted, concept_terms, target_terms or []):
                    raise CustomConceptError(f"the sentence does not support the relationship: it must name both {concept_terms[0]!r} and {(target_terms or ['the prerequisite'])[0]!r} (or one of their aliases)")
                return paragraph.page_number, paragraph.section_title or ""
    raise CustomConceptError("the quote is not a sentence of that paper" + (f" on page {page_number}" if page_number is not None else ""))


def add_prerequisite(concept, prerequisite, quote="", page_number=None, section="", today=None, paper=None, session_id=""):
    """Confirm that custom `concept` needs `prerequisite` (a registry concept or subject with study hours), with the paper sentence that says so. Returns the stored edge.
    CustomConceptError for an unknown concept or target, a self-dependency, a duplicate or too many edges. With `paper` (the session's paper) the quote must be an exact sentence of it: the edge is stored verified,
    with the page and section the paper gives; without one it is stored as unverified."""
    path = store_path()
    if path is None:
        raise CustomConceptError(f"there is nowhere to keep it: set {ENV} or PREREQAI_PROFILE_DIR")
    target, problem = _target(prerequisite)
    if problem:
        raise CustomConceptError(problem)
    verified = paper is not None
    with locked(path):
        concepts, stored_problem = load(path)
        if stored_problem:
            raise CustomConceptError(stored_problem)
        item = next((c for c in concepts if c["name"].lower() == str(concept).strip().lower()), None)
        if item is None:
            raise CustomConceptError(f"{concept!r} is not a confirmed custom concept")
        if verified:
            page_number, found_section = verify_quote(paper, quote, page_number, [item["name"], *item["aliases"]], _target_terms(target))
            section = section or found_section
        if target.lower() == item["name"].lower():
            raise CustomConceptError(f"{item['name']} cannot be its own prerequisite")
        if any(n["name"] == target for n in item["prerequisites"]):
            raise CustomConceptError(f"{target} is already a confirmed prerequisite of {item['name']}")
        if len(item["prerequisites"]) >= MAX_PREREQUISITES:
            raise CustomConceptError(f"{item['name']} already has {MAX_PREREQUISITES} prerequisites")
        from datetime import date

        edge = {"name": target, "quote": str(quote)[:400], "page_number": page_number if isinstance(page_number, int) and not isinstance(page_number, bool) else None, "section": str(section)[:120],
                "confirmed_on": (today or date.today()).isoformat(), "verified": verified, "verified_session": str(session_id)[:80] if verified else ""}
        item["prerequisites"] = [*item["prerequisites"], edge]
        _write(path, concepts)
    return {"concept": item["name"], **edge}


def verify_prerequisite(concept, prerequisite, paper, session_id=""):
    """Check the stored quote of a confirmed prerequisite against `paper` and mark it verified (with the page the paper gives). Returns the edge; CustomConceptError when there is no such edge or the quote is not a sentence of the paper."""
    path = store_path()
    if path is None:
        raise CustomConceptError(f"there is nowhere to keep it: set {ENV} or PREREQAI_PROFILE_DIR")
    with locked(path):
        concepts, problem = load(path)
        if problem:
            raise CustomConceptError(problem)
        item = next((c for c in concepts if c["name"].lower() == str(concept).strip().lower()), None)
        edge = next((n for n in (item["prerequisites"] if item else []) if n["name"].lower() == str(prerequisite).strip().lower()), None)
        if item is None or edge is None:
            raise CustomConceptError(f"{prerequisite!r} is not a confirmed prerequisite of {concept!r}")
        edge["page_number"], found_section = verify_quote(paper, edge["quote"], edge["page_number"], [item["name"], *item["aliases"]], _target_terms(_target(edge["name"])[0] or edge["name"]))
        edge["section"] = edge["section"] or found_section
        edge["verified"], edge["verified_session"] = True, str(session_id)[:80]
        _write(path, concepts)
    return {"concept": item["name"], **edge}


def remove_prerequisite(concept, prerequisite):
    """Forget a confirmed prerequisite; True when it existed."""
    path = store_path()
    if path is None:
        return False
    with locked(path):
        concepts, problem = load(path)
        if problem:
            raise CustomConceptError(problem)
        item = next((c for c in concepts if c["name"].lower() == str(concept).strip().lower()), None)
        kept = [n for n in (item["prerequisites"] if item else []) if n["name"].lower() != str(prerequisite).strip().lower()]
        if item is None or len(kept) == len(item["prerequisites"]):
            return False
        item["prerequisites"] = kept
        _write(path, concepts)
    return True


def confirmed_rules():
    """{custom concept: [confirmed prerequisite names]} for the plan; only what the learner confirmed and whose quote was verified against a paper (an unusable store gives none)."""
    rules = {c["name"]: [n["name"] for n in c["prerequisites"] if n.get("verified")] for c in load()[0]}
    return {name: needs for name, needs in rules.items() if needs}
