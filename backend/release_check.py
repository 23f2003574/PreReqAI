"""The release gate that a tag must pass before anything is built or published: `python -m backend.release_check v0.1.0` exits 0 only when the tag is exactly "v" + backend/version.py's __version__ (a release candidate or a
pre-release suffix is not that version, and neither is a tag without the "v"), and prints the version for the workflow. A mismatch exits 1 with the reason; a malformed call exits 2."""
import re
import sys

from backend.version import __version__

TAG = re.compile(r"v(\d+\.\d+\.\d+)")


def check(tag, version=__version__):
    """(ok, message): whether `tag` names exactly `version`."""
    match = TAG.fullmatch(tag or "")
    if not match:
        return False, f"the tag {tag!r} is not of the form vMAJOR.MINOR.PATCH"
    if match.group(1) != version:
        return False, f"the tag {tag} is for version {match.group(1)}, but backend/version.py says {version}"
    return True, version


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: python -m backend.release_check vMAJOR.MINOR.PATCH", file=sys.stderr)
        return 2
    ok, message = check(argv[0])
    print(message, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
