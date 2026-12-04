"""The committed OpenAPI snapshot (backend/openapi_snapshot.json): a deterministic rendering of /openapi.json, so an API change shows up in review and a test fails when the document and the snapshot differ.
The document is rendered by a fresh interpreter with no PREREQAI_* setting, so the snapshot describes the default server (the optional recovery-decision API, enabled by a setting, is not part of it) whatever the caller's environment.
Regenerate after an intended change: python -m backend.openapi_contract"""
import json
import os
import subprocess
import sys
from pathlib import Path

SNAPSHOT = Path(__file__).resolve().parent / "openapi_snapshot.json"


def _plain(node):
    """FastAPI releases differ in whether an uploaded file's schema also says `"format": "binary"` next to `"contentMediaType": "application/octet-stream"` (0.165.1 adds it, 0.162 for Python 3.10 does not); the two say the same thing, so the snapshot keeps only the media type and one snapshot holds on every supported version."""
    if isinstance(node, dict):
        if node.get("contentMediaType") == "application/octet-stream" and node.get("format") == "binary":
            node = {key: value for key, value in node.items() if key != "format"}
        return {key: _plain(value) for key, value in node.items()}
    return [_plain(item) for item in node] if isinstance(node, list) else node


def _document():
    from backend.main import app

    return json.dumps(_plain(app.openapi()), indent=2, sort_keys=True, ensure_ascii=True) + "\n"


def render():
    env = {key: value for key, value in os.environ.items() if not key.startswith("PREREQAI_")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    done = subprocess.run([sys.executable, "-m", "backend.openapi_contract", "--print"], env=env, cwd=Path(__file__).resolve().parent.parent, capture_output=True, text=True, timeout=120, check=True)
    return done.stdout


if __name__ == "__main__":
    if "--print" in sys.argv:
        sys.stdout.write(_document())
    else:
        SNAPSHOT.write_text(render(), encoding="utf-8", newline="\n")
        print(f"wrote {SNAPSHOT}")
