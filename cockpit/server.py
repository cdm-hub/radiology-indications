"""Local cockpit server: one HTML page + a small JSON API over the same pipeline.

    python -m cockpit.server            # http://localhost:8765
    python -m cockpit.server --port 9000

No extra dependencies (standard-library HTTP server). Live mode calls Claude
through indication.generator exactly like the Streamlit app did.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

from indication.data_source import LIVE, REFERENCE, JsonFolderSource  # noqa: E402
from indication.pipeline import build_view  # noqa: E402

load_dotenv(ROOT / ".env")
STATIC = Path(__file__).resolve().parent / "static"
SOURCE = JsonFolderSource()
DEFAULT_MODEL = os.environ.get("INDICATION_MODEL", "claude-opus-5-5")


def study(eid: str, mode: str) -> dict:
    enc = SOURCE.get(eid)
    if mode == "live":
        d = LIVE.get(eid)
        view = build_view(enc, LIVE.output(eid), "live", d.get("model", "")) if d else None
    else:
        view = build_view(enc, REFERENCE.output(eid), "reference", "reference")
    return {
        "id": eid,
        "encounter": enc.model_dump(),
        "view": view.model_dump(exclude={"encounter"}) if view else None,
    }


def all_studies(mode: str) -> list[dict]:
    rows = [study(i, mode) for i in SOURCE.list_ids()]
    return sorted(rows, key=lambda r: r["encounter"]["order"]["ordered_at"])


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # quiet
        pass

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200) -> None:
        self._send(code, json.dumps(obj).encode(), "application/json")

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path == "/api/studies":
            return self._json({
                "mode": q.get("mode", ["demo"])[0],
                "has_key": bool(os.environ.get("ANTHROPIC_API_KEY")),
                "model": DEFAULT_MODEL,
                "studies": all_studies(q.get("mode", ["demo"])[0]),
            })
        name = u.path.strip("/") or "index.html"
        f = (STATIC / name).resolve()
        if STATIC in f.parents and f.is_file():
            ctype = {".html": "text/html", ".js": "text/javascript", ".css": "text/css",
                     ".svg": "image/svg+xml"}.get(f.suffix, "application/octet-stream")
            return self._send(200, f.read_bytes(), ctype + "; charset=utf-8")
        self._send(404, b"not found", "text/plain")

    def do_POST(self):
        u = urlparse(self.path)
        if u.path != "/api/generate":
            return self._send(404, b"not found", "text/plain")
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0)) or 2) or "{}")
        eid, model = body.get("id"), body.get("model") or DEFAULT_MODEL
        if eid not in SOURCE.list_ids():
            return self._json({"error": f"unknown study {eid}"}, 400)
        try:
            from indication.generator import generate

            out = generate(SOURCE.get(eid), model=model)
            LIVE.save(eid, out, model)
        except Exception as exc:  # surface any API/auth error to the page
            return self._json({"error": f"{type(exc).__name__}: {exc}"}, 502)
        self._json(study(eid, "live"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    url = f"http://localhost:{a.port}"
    print(f"Cockpit running at {url}  (Ctrl+C to stop)")
    if not a.no_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
