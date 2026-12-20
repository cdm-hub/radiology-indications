"""Local cockpit server: one HTML page + a small JSON API over the same pipeline.

    python -m cockpit.server            # http://localhost:8765
    python -m cockpit.server --port 9000

No extra dependencies (standard-library HTTP server). Live mode calls Claude
through indication.generator.

Epic / FHIR routes (see docs/EPIC.md):
    /launch?iss=...&launch=...   SMART on FHIR launch (EHR launch or standalone)
    /callback                    OAuth redirect URI
    /api/ehr                     the launched patient's study
    /mock-fhir/...               local FHIR server with the 20 synthetic cases
    /cds-services[/<id>]         CDS Hooks discovery + order-sign service
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

from indication.data_source import LIVE, REFERENCE, JsonFolderSource  # noqa: E402
from indication.pipeline import build_view  # noqa: E402
from ehr import cds_hooks, mock_fhir, smart  # noqa: E402
from ehr.fhir_source import FhirClient, FhirError, load_encounter  # noqa: E402
from ehr.service import view_dict  # noqa: E402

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


PORT = 8765
SESSIONS: dict[str, dict] = {}  # sid -> {iss, token, patient, encounter, order_id, draft}
PENDING: dict[str, dict] = {}   # oauth state -> pending launch
SANDBOX_PATIENTS = [  # Epic public sandbox test patients (FHIR IDs)
    {"id": "erXuFYUfucBZaryVksYEcMg3", "name": "Camila Lopez"},
    {"id": "eq081-VQEgP8drUUqCWzHfw3", "name": "Derrick Lin"},
]


def base_url() -> str:
    return os.environ.get("APP_BASE_URL", f"http://localhost:{PORT}").rstrip("/")


def mock_base() -> str:
    return base_url() + "/mock-fhir"


def is_mock(iss: str) -> bool:
    return iss.rstrip("/") == mock_base()


def client_for(sess: dict) -> FhirClient:
    if is_mock(sess["iss"]):  # answer in-process; no HTTP round trip to ourselves
        return FhirClient(sess["iss"], sess.get("token", ""), opener=mock_fhir.opener(sess["iss"]))
    return FhirClient(sess["iss"], sess.get("token", ""))


def ehr_study(sess: dict) -> dict:
    if not sess.get("patient"):
        return {"need_patient": True,
                "patients": mock_fhir.patients() if is_mock(sess["iss"]) else SANDBOX_PATIENTS}
    enc, info = load_encounter(client_for(sess), sess["patient"], sess.get("encounter", ""),
                               sess.get("order_id", ""), sess.get("draft"))
    info["iss"] = sess["iss"]
    info["mock"] = is_mock(sess["iss"])
    return view_dict(enc, info, sess["patient"] if is_mock(sess["iss"]) else "")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # quiet
        pass

    def _send(self, code: int, body: bytes, ctype: str, headers: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        if urlparse(self.path).path.startswith(("/cds-services", "/mock-fhir")):
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200) -> None:
        self._send(code, json.dumps(obj).encode(), "application/json")

    def _redirect(self, url: str, cookie: str = "") -> None:
        h = {"Location": url}
        if cookie:
            h["Set-Cookie"] = f"ri_sid={cookie}; Path=/; HttpOnly; SameSite=Lax"
        self._send(302, b"", "text/plain", h)

    def _sid(self) -> str:
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "ri_sid":
                return v
        return ""

    def _body(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length", 0) or 0)
            return json.loads(self.rfile.read(n) or b"{}") if n else {}
        except ValueError:
            return {}

    def do_OPTIONS(self):
        self._send(204, b"", "text/plain")

    # ---------------------------------------------------------------- SMART launch
    def _launch(self, q: dict) -> None:
        iss = (q.get("iss", [""])[0] or os.environ.get("FHIR_ISS", "") or mock_base()).rstrip("/")
        allowed = {mock_base(), os.environ.get("FHIR_ISS", "").rstrip("/"),
                   "https://fhir.epic.com/interconnect-fhir-oauth/api/FHIR/R4"} | {
            x.strip().rstrip("/") for x in os.environ.get("ALLOWED_ISS", "").split(",") if x.strip()}
        if iss not in allowed:
            return self._send(400, f"Unknown FHIR server {iss}. Add it to ALLOWED_ISS in .env.".encode(), "text/plain")
        launch = q.get("launch", [""])[0]
        client_id = "local-mock" if is_mock(iss) else os.environ.get("EPIC_CLIENT_ID", "")
        if not client_id:
            return self._send(400, b"Set EPIC_CLIENT_ID in .env (see docs/EPIC.md), then restart.", "text/plain")
        try:
            cfg = {"authorization_endpoint": mock_base() + "/authorize", "token_endpoint": mock_base() + "/token"} \
                if is_mock(iss) else smart.discover(iss)
            url, pending = smart.authorize_url(cfg, client_id, base_url() + "/callback", iss, launch)
        except Exception as exc:
            return self._send(502, f"SMART discovery failed: {exc}".encode(), "text/plain")
        PENDING[pending["state"]] = pending
        self._redirect(url)

    def _callback(self, q: dict) -> None:
        if "error" in q:
            return self._send(400, f"Authorization failed: {q['error'][0]} {q.get('error_description', [''])[0]}".encode(), "text/plain")
        pending = PENDING.pop(q.get("state", [""])[0], None)
        for k in [k for k, v in PENDING.items() if time.time() - v["created"] > 900]:
            PENDING.pop(k, None)
        if not pending or time.time() - pending["created"] > 900:
            return self._send(400, b"Unknown or expired launch. Start again from the EHR.", "text/plain")
        try:
            if is_mock(pending["iss"]):
                code = q.get("code", [""])[0]
                tok = {"access_token": "mock", "patient": "" if code == "none" else code}
            else:
                tok = smart.exchange_code(pending, q.get("code", [""])[0])
        except Exception as exc:
            return self._send(502, f"Token exchange failed: {exc}".encode(), "text/plain")
        sid = secrets.token_urlsafe(24)
        SESSIONS[sid] = {"iss": pending["iss"], "token": tok["access_token"], "patient": tok.get("patient", ""),
                         "encounter": tok.get("encounter", ""), "order_id": "", "draft": None}
        self._redirect("/#ehr", cookie=sid)

    def _mock_fhir_get(self, path: str, q: dict) -> None:
        if path == "/.well-known/smart-configuration":
            return self._json({"authorization_endpoint": mock_base() + "/authorize",
                               "token_endpoint": mock_base() + "/token",
                               "capabilities": ["launch-ehr", "launch-standalone", "context-ehr-patient"],
                               "code_challenge_methods_supported": ["S256"]})
        if path == "/authorize":  # approve instantly; the "code" carries the patient (or "none")
            if q.get("redirect_uri", [""])[0] != base_url() + "/callback":
                return self._send(400, b"bad redirect_uri", "text/plain")
            launch = q.get("launch", [""])[0]
            code = launch if launch in mock_fhir.store()["by_patient"] else "none"
            sep = "&" if "?" in q["redirect_uri"][0] else "?"
            return self._redirect(q["redirect_uri"][0] + sep + f"code={code}&state={q.get('state', [''])[0]}")
        code, body = mock_fhir.handle(path + ("?" + urlparse(self.path).query if urlparse(self.path).query else ""))
        self._send(code, json.dumps(body).encode(), "application/fhir+json")

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path == "/launch":
            return self._launch(q)
        if u.path == "/callback":
            return self._callback(q)
        if u.path.startswith("/mock-fhir"):
            return self._mock_fhir_get(u.path[len("/mock-fhir"):], q)
        if u.path == "/cds-services":
            return self._json(cds_hooks.DISCOVERY)
        if u.path == "/api/ehr":
            sess = SESSIONS.get(self._sid())
            if not sess:
                return self._json({"error": "No EHR session. Launch from Epic or open /launch."}, 401)
            try:
                return self._json(ehr_study(sess))
            except Exception as exc:
                return self._json({"error": f"{type(exc).__name__}: {exc}"}, 502)
        if u.path == "/api/config":
            return self._json({"epic_client_id": bool(os.environ.get("EPIC_CLIENT_ID")),
                               "has_key": bool(os.environ.get("ANTHROPIC_API_KEY")),
                               "mock_launch": f"/launch?iss={mock_base()}&launch=ED-001"})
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
        if u.path == "/mock-fhir/token":
            return self._json({"access_token": "mock", "token_type": "Bearer", "expires_in": 3600})
        if u.path.startswith("/cds-services/"):
            sid = u.path.rsplit("/", 1)[-1]
            if sid not in (cds_hooks.SERVICE_ID, cds_hooks.SERVICE_ID + "-select"):
                return self._send(404, b"unknown service", "text/plain")
            req = self._body()
            opener = mock_fhir.opener(req.get("fhirServer", "")) if is_mock(req.get("fhirServer", "")) else None
            try:
                return self._json(cds_hooks.handle(req, base_url(), opener))
            except Exception as exc:  # a CDS service must never break ordering
                return self._json({"cards": [], "error": f"{type(exc).__name__}: {exc}"})
        if u.path == "/api/feedback":  # one line per rating, for the informal accuracy check
            if "application/json" not in (self.headers.get("Content-Type") or ""):
                return self._send(415, b"json only", "text/plain")
            b = self._body()
            b["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            with open(ROOT / "data" / "feedback.jsonl", "a") as fh:
                fh.write(json.dumps(b) + "\n")
            return self._json({"ok": True})
        if u.path == "/api/ehr/select":
            sess = SESSIONS.get(self._sid())
            if not sess:
                return self._json({"error": "No EHR session."}, 401)
            b = self._body()
            new = dict(sess)
            if "patient" in b:  # new patient: drop everything tied to the old one
                new.update(patient=b["patient"], order_id="", draft=None, encounter="")
            if "order_id" in b:
                new.update(order_id=b["order_id"], draft=None)
            if "draft" in b:
                new["draft"] = b["draft"] or None
            try:
                study = ehr_study(new)
            except Exception as exc:  # keep the old session so the page can recover
                return self._json({"error": f"{type(exc).__name__}: {exc}"}, 502)
            sess.update(new)
            return self._json(study)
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
    ap.add_argument("--https", action="store_true",
                    help="serve https://localhost with a self-signed certificate (if Epic wants an https redirect URI)")
    a = ap.parse_args()
    global PORT
    PORT = a.port
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    url = f"http://localhost:{a.port}"
    if a.https:
        import ssl
        import subprocess
        certs = ROOT / ".certs"
        cert, key = certs / "localhost.pem", certs / "localhost-key.pem"
        if not cert.exists():
            certs.mkdir(exist_ok=True)
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "825",
                            "-keyout", str(key), "-out", str(cert), "-subj", "/CN=localhost",
                            "-addext", "subjectAltName=DNS:localhost"], check=True, capture_output=True)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
        url = f"https://localhost:{a.port}"
        os.environ.setdefault("APP_BASE_URL", url)
    print(f"Cockpit running at {url}  (Ctrl+C to stop)")
    if not a.no_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
