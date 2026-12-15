"""The structure of an equation read from the text layer: its sides, its relation, the operators it uses, a readable rendering and the symbols it uses with what the paper says they mean.

Nothing here is invented. The sides are the text before and after the first relation (=, ≈, ∝, ≡, :=, ←) that is not inside brackets, the operators are recognised from the symbols and function names present, the rendering only repairs what the text layer
garbles (a fraction bar read as "(a)/(b)", a stray full stop, runs of spaces), and a symbol's meaning is the paper's own words from the symbol glossary (parsing/equation_links.py) or absent. An equation with no relation (an objective such as
"max_pi E[r] - beta D_KL(...)") has no sides, which is said by `relation == ""`, not guessed."""
import re

RELATIONS = ("≈", "∝", "≡", "≜", ":=", "←", "≤", "≥", "=")
_OPENERS, _CLOSERS = "([{⟨", ")]}⟩"
OPERATORS = (("sum", r"[∑Σ]|\bsum\b"), ("product", r"[∏Π]|\bprod\b"), ("integral", r"[∫]|\bint\b"), ("expectation", r"\bE\s*[\[_(]|\bE[a-zA-Z∼]|𝔼|\bE(?=[xyzπ∼])"), ("logarithm", r"\blog\b|\bln\b"), ("exponential", r"\bexp\b|\be\^"),
             ("sigmoid", r"σ|\bsigmoid\b"), ("softmax", r"\bsoftmax\b"), ("optimisation", r"\barg\s*(?:max|min)\b|\bmax\b|\bmin\b"), ("divergence", r"D\s*KL|\bKL\b|𝐷KL|DKL"), ("norm", r"\|\|"), ("gradient", r"∇|∂"),
             ("fraction", r"/"), ("square root", r"√|\bsqrt\b"))
_NOT_SYMBOLS = frozenset({"Σ", "Π", "∑", "∏", "exp", "log", "ln", "max", "min", "argmax", "argmin", "sum", "prod", "softmax", "sigmoid", "where", "for", "and", "if", "otherwise", "with", "the", "KL", "DKL", "arg", "sin", "cos", "tan", "tanh", "relu"})
_SYMBOL = re.compile(r"[A-Za-zΑ-ωϕθπσβγδ][A-Za-z0-9ΑΩα-ωϕ∗′ˆ]{0,3}")


def _group_end(text, start):
    """The index just after the bracket group that opens at `start`, or None when it never closes."""
    depth = 0
    for index in range(start, len(text)):
        if text[index] in _OPENERS:
            depth += 1
        elif text[index] in _CLOSERS:
            depth -= 1
            if depth == 0:
                return index + 1
    return None


def _group_start(text, end):
    depth = 0
    for index in range(end - 1, -1, -1):
        if text[index] in _CLOSERS:
            depth += 1
        elif text[index] in _OPENERS:
            depth -= 1
            if depth == 0:
                return index
    return None


_SIMPLE = re.compile(r"[\w.∗′]+(?:\([^()]*\))?")


def render(expression):
    """A readable form of the equation: fraction bars read as "(a)/(b)" become "a / b" (the brackets of a simple term dropped), stray full stops before a closing bracket and runs of spaces are removed. The meaning is unchanged."""
    text = " ".join(str(expression).split())
    text = re.sub(r"\s\.(?=\s*[)\]])", "", text)
    for _ in range(20):
        slash = next((m for m in re.finditer(r"\)\s*/\s*\(", text)), None)
        if slash is None:
            break
        end_left, start_right = slash.start() + 1, slash.end() - 1
        left_start, right_end = _group_start(text, end_left), _group_end(text, start_right)
        if left_start is None or right_end is None:
            break
        left, right = text[left_start + 1:end_left - 1].strip(), text[start_right + 1:right_end - 1].strip()
        wrap = lambda part: part if _SIMPLE.fullmatch(part) else f"({part})"
        text = text[:left_start] + f"{wrap(left)} / {wrap(right)}" + text[right_end:]
    return text


def split(expression):
    """(lhs, relation, rhs): the text before and after the first relation outside any bracket; ("", "", expression) when there is none or a side would be empty. `=` inside `<=`-like pairs is read as part of them."""
    text = " ".join(str(expression).split())
    depth = 0
    for index, char in enumerate(text):
        if char in _OPENERS:
            depth += 1
        elif char in _CLOSERS:
            depth = max(0, depth - 1)
        elif depth == 0:
            relation = next((r for r in RELATIONS if text.startswith(r, index)), None)
            if relation:
                lhs, rhs = text[:index].strip(), text[index + len(relation):].strip()
                if lhs and rhs:
                    return lhs, relation, rhs
                return "", "", text
    return "", "", text


def operators_of(expression):
    """The operators the equation uses, in a fixed order: ["sum", "logarithm", ...]."""
    text = " ".join(str(expression).split())
    return [name for name, pattern in OPERATORS if re.search(pattern, text)]


def symbols_of(expression):
    """The distinct symbols (letters and Greek letters with their short subscripts, as the text layer writes them) the equation uses, in order of first use, without function names."""
    seen = []
    for match in _SYMBOL.finditer(re.sub(r"\b(?:exp|log|ln|max|min|argmax|argmin|softmax|sigmoid|where|for|and|otherwise|if|with)\b", " ", str(expression))):
        token = match.group(0)
        if token not in _NOT_SYMBOLS and token not in seen:
            seen.append(token)
    return seen


_DOUBLED = re.compile(r"(?:(.)\1){3,}")  # "((yy22||xx))": a layout that draws a glyph twice (stacked fraction parts) reads every character of the run twice
_RESIDUE = re.compile(r"\{z(?![A-Za-z])|\(\|\)|\(\}\)|/\(\||[\ue000-\uf8ff]")  # the pieces of an under-brace and of a large bracket, which the text layer reads as characters
_FUNCTION_WORDS = frozenset("log exp max min arg argmax argmin sin cos tan tanh ln softmax sigmoid relu sum prod top topk".split())
_WORD = re.compile(r"\b[a-z]{2,}\b")


def garble_signs(expression):
    """Why the text layer's reading of `expression` cannot be trusted ([] when nothing shows): a run of doubled glyphs, the pieces of a brace or bracket read as characters, or a run of three words of
    prose that is not a function name. Deterministic and provisional: it was set on the two benchmark papers with equations (DPO, Mixtral), so it finds the garbling seen there, not every kind."""
    text = "".join(expression.split())
    signs = []
    if _DOUBLED.search(text):
        signs.append("doubled glyphs")
    if _RESIDUE.search(expression):
        signs.append("brace or bracket residue")
    words = [w.group(0) in _FUNCTION_WORDS for w in _WORD.finditer(expression)]
    spans = [m.span() for m in _WORD.finditer(expression)]
    for i in range(len(words) - 2):
        if not any(words[i:i + 3]) and all(expression[spans[j][1]:spans[j + 1][0]].strip() == "" for j in (i, i + 1)):
            signs.append("prose inside the expression")
            break
    return signs


def is_reliable(equation):
    """False for an equation whose extraction is garbled: it is shown with a warning and is not used as evidence for a quiz question or a recommended skill. A session saved before the check existed is checked here."""
    return not (getattr(equation, "quality", "") == "garbled" or (not getattr(equation, "quality", "") and garble_signs(equation.expression)))


def annotate(equation, glossary=()):
    """Sets the structure on an Equation (lhs, rhs, relation, operators, rendered, symbols) and returns it; `glossary` ([{symbol, meaning, sentence, page_number, section}]) gives each symbol the paper's own meaning where it states one."""
    lhs, relation, rhs = split(equation.expression)
    meanings = {item["symbol"]: item for item in glossary}
    equation.lhs, equation.relation, equation.rhs = render(lhs) if lhs else "", relation, render(rhs)
    equation.rendered = render(equation.expression)
    equation.quality_notes = garble_signs(equation.expression)
    equation.quality = "garbled" if equation.quality_notes else "ok"  # the extracted expression itself is kept as it was read
    equation.operators = operators_of(equation.expression)
    equation.symbols = [{"symbol": s, **({"meaning": meanings[s]["meaning"], "sentence": meanings[s]["sentence"], "page_number": meanings[s]["page_number"]} if s in meanings else {})} for s in symbols_of(equation.expression)]
    return equation
