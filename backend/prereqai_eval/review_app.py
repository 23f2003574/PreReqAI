"""A local, blind review app: `python -m backend.prereqai_eval.review_app LABEL_SET [--priority N] [--port P]`.

It serves one page on 127.0.0.1 only. The reviewer sees each item's context and choices, never the AI's label (the sheet is built with `export_sheet(reveal_ai=False)`), picks a decision per item, and submits; the decisions are recorded through the same `import_sheet` the file workflow uses, so every check (known ids, allowed choices, reviewer name, kind, date) and the review store are the same. Nothing leaves the machine: no network calls, no third-party assets.
A submission needs the random token printed at start (a page opened from another site cannot know it), and a request whose Host is not the loopback address is refused (DNS rebinding)."""
import argparse
import hashlib
import json
import secrets
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import review

PAGE = """<!doctype html><meta charset="utf-8"><title>Blind review: __SET__</title>
<style>body{font:15px/1.5 system-ui,sans-serif;max-width:52rem;margin:2rem auto;padding:0 1rem}fieldset{margin:1rem 0;border:1px solid #bbb;border-radius:6px}pre{white-space:pre-wrap}button{font-size:1rem;padding:.5rem 1rem}#msg{margin:1rem 0;font-weight:600}.note{color:#555}</style>
<h1>Blind review: __SET__</h1>
<p class="note">The AI's label is hidden. Choose what you think is right; leave an item empty to skip it. Decisions are saved on this computer only.</p>
<label>Your name <input id="name" autocomplete="off"></label> <label>Reviewer key <input id="key" type="password" autocomplete="off"></label>
<form id="form"></form><button id="send">Save decisions</button><div id="msg" role="status"></div>
<script>
const TOKEN = "__TOKEN__";
const el = (tag, text) => { const n = document.createElement(tag); if (text !== undefined) n.textContent = text; return n; };
fetch("/sheet").then(r => r.json()).then(sheet => {
  const form = document.getElementById("form");
  sheet.items.forEach(item => {
    const box = el("fieldset"); box.appendChild(el("legend", item.id));
    const ctx = typeof item.context === "string" ? {text: item.context} : item.context; const shown = Object.assign({}, ctx); delete shown.passages;
    box.appendChild(el("pre", JSON.stringify(shown, null, 1)));
    (ctx.passages || []).forEach(p => { const q = el("blockquote", p.sentence); q.className = "passage"; const src = el("div", "paper text, page " + p.page); src.className = "src"; box.appendChild(q); box.appendChild(src); });
    if (ctx.passages && !ctx.passages.length) box.appendChild(el("p", "No passage from the paper was found for this item."));
    item.choices.forEach(choice => { const label = el("label"); const radio = el("input"); radio.type = "radio"; radio.name = item.id; radio.value = choice;
      label.appendChild(radio); label.appendChild(document.createTextNode(" " + choice + "  ")); box.appendChild(label); });
    form.appendChild(box);
  });
  document.getElementById("send").onclick = () => {
    const decisions = {}; sheet.items.forEach(i => { const c = form.querySelector('input[name="' + CSS.escape(i.id) + '"]:checked'); if (c) decisions[i.id] = c.value; });
    fetch("/submit", {method: "POST", headers: {"Content-Type": "application/json", "X-Review-Token": TOKEN},
      body: JSON.stringify({reviewer: document.getElementById("name").value, key: document.getElementById("key").value, decisions})})
      .then(r => r.json()).then(r => { document.getElementById("msg").textContent = r.error ? "Not saved: " + r.error : "Saved " + r.recorded + " decision(s)."; });
  };
});
</script>"""


def make_server(label_set, folder=None, priority=None, port=0, token=None):
    """(server, token) for a review of `label_set`, bound to the loopback address; `port` 0 picks a free one."""
    token = token or secrets.token_urlsafe(24)
    base = review.export_sheet(label_set, reveal_ai=False, priority=priority, folder=folder)
    assert base["blind"] and not any("ai_label" in row for row in base["items"])

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # no request log: nothing about the reviewer or the items goes to a terminal or file
            pass

        def _send(self, status, body, kind="application/json"):
            data = body if isinstance(body, bytes) else body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'")
            self.end_headers()
            self.wfile.write(data)

        def _local(self):
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
            return host in ("127.0.0.1", "localhost", "::1")

        def do_GET(self):
            if not self._local():
                return self._send(403, json.dumps({"error": "this app answers on the loopback address only"}))
            if self.path == "/":
                return self._send(200, PAGE.replace("__SET__", label_set).replace("__TOKEN__", token), "text/html")
            if self.path == "/sheet":
                return self._send(200, json.dumps(base))
            self._send(404, json.dumps({"error": "not found"}))

        def do_POST(self):
            if not self._local() or self.path != "/submit":
                return self._send(403 if not self._local() else 404, json.dumps({"error": "refused"}))
            if not secrets.compare_digest(self.headers.get("X-Review-Token") or "", token):
                return self._send(403, json.dumps({"error": "missing or wrong token"}))
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if not 0 < length <= 1_000_000:
                    raise ValueError("the request is empty or too large")
                raw = self.rfile.read(length)
                body = json.loads(raw)
                decisions = body.get("decisions")
                if not isinstance(decisions, dict):
                    raise ValueError("decisions must be an object of item id to choice")
                sheet = {**base, "reviewer": {"name": str(body.get("reviewer", "")), "kind": "human", "key": str(body.get("key", ""))}, "reviewed_on": "",
                         "items": [{**row, "decision": decisions.get(row["id"])} for row in base["items"]]}
                recorded = review.import_sheet(sheet, folder, raw=raw)
            except (ValueError, review.ReviewError, AttributeError, TypeError) as error:
                return self._send(400, json.dumps({"error": str(error)}))
            self._send(200, json.dumps({"recorded": recorded, "sha256": hashlib.sha256(raw).hexdigest()[:12]}))

    return ThreadingHTTPServer(("127.0.0.1", port), Handler), token


def main(argv=None):
    parser = argparse.ArgumentParser(description="a local blind review app")
    parser.add_argument("label_set", choices=sorted(review.LABEL_SETS))
    parser.add_argument("--priority", type=int, default=None, metavar="N", help="only the N items a person should settle first")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--folder", default=None, help="where the review store is kept (default: the repository's reviews folder)")
    args = parser.parse_args(argv)
    try:
        server, token = make_server(args.label_set, args.folder, args.priority, args.port)
    except (review.ReviewError, OSError) as error:
        print(f"cannot start: {error}", file=sys.stderr)
        return 1
    print(f"Blind review of {args.label_set}: http://127.0.0.1:{server.server_address[1]}/  (Ctrl-C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
