"""A small parser for the YAML subset the CI workflows use (block mappings and sequences, flow lists, quoted and block scalars, comments), so the workflow tests assert on its STRUCTURE
(which job has which step, what a step runs) instead of on substrings of its text, without adding a YAML dependency to the hashed lockfiles."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _scalar(text):
    text = text.strip()
    if text.startswith("[") and text.endswith("]"):
        return [_scalar(part) for part in re.findall(r'"[^"]*"|\'[^\']*\'|[^,\s][^,]*', text[1:-1])]
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1]
    text = re.sub(r"\s+#.*$", "", text)
    return {"true": True, "false": False}.get(text, text)


def _clean(line):
    return re.sub(r"\s+#(?=\s|$).*$", "", line) if "#" in line and not re.search(r"[\"'].*#.*[\"']", line) else line


def parse(text):
    lines = text.splitlines()
    pos = 0

    def indent(line):
        return len(line) - len(line.lstrip())

    def skip():
        nonlocal pos
        while pos < len(lines) and (not lines[pos].strip() or lines[pos].lstrip().startswith("#")):
            pos += 1

    def block_scalar(style, parent):
        nonlocal pos
        body = []
        while pos < len(lines) and (not lines[pos].strip() or indent(lines[pos]) > parent):
            body.append(lines[pos])
            pos += 1
        width = min((indent(line) for line in body if line.strip()), default=0)
        body = [line[width:] for line in body]
        return "\n".join(body).strip("\n") + "\n" if style.startswith("|") else " ".join(line.strip() for line in body if line.strip()) + "\n"

    def value(rest, parent):
        nonlocal pos
        rest = rest.strip()
        if re.match(r"^[|>][+-]?$", rest):
            return block_scalar(rest, parent)
        if rest:
            return _scalar(_clean(rest))
        skip()
        if pos < len(lines) and (indent(lines[pos]) > parent or (lines[pos].lstrip().startswith("- ") and indent(lines[pos]) == parent)):
            return node(indent(lines[pos]))
        return None

    def node(level):
        nonlocal pos
        skip()
        if lines[pos].lstrip().startswith("- "):
            items = []
            while True:
                skip()
                if pos >= len(lines) or indent(lines[pos]) != level or not lines[pos].lstrip().startswith("- "):
                    return items
                lines[pos] = " " * (level + 2) + lines[pos].lstrip()[2:]  # the item's first key becomes an ordinary key of a deeper mapping
                items.append(node(level + 2) if re.match(r"^[\w.\-\"']+:(\s|$)", lines[pos].strip()) else _scalar(lines[pos].strip()) if not advance() else None)
        mapping = {}
        while True:
            skip()
            if pos >= len(lines) or indent(lines[pos]) != level:
                return mapping
            key, _, rest = lines[pos].strip().partition(":")
            pos += 1
            mapping[key.strip("\"'")] = value(rest, level)

    def advance():
        nonlocal pos
        pos += 1
        return False

    skip()
    return node(indent(lines[pos]))


def load(name="prereqai.yml"):
    return parse((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))


def steps(job):
    return job.get("steps") or []


def step_text(step):
    return str(step.get("run", "")) + " " + str(step.get("uses", "")) + " " + str(step.get("with", ""))


def find_step(job, needle):
    """The first step of `job` whose name or command contains `needle`, or None."""
    return next((s for s in steps(job) if needle in str(s.get("name", "")) or needle in step_text(s)), None)


def step_index(job, needle):
    for number, step in enumerate(steps(job)):
        if needle in str(step.get("name", "")) or needle in step_text(step):
            return number
    raise AssertionError(f"no step mentions {needle!r}")
