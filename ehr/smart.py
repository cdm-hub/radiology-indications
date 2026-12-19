"""SMART on FHIR app launch (public client + PKCE), written for Epic.

Two ways in:
  * EHR launch: Epic (or Epic's sandbox launcher) opens  /launch?iss=<FHIR base>&launch=<token>
  * Standalone: /launch?iss=<FHIR base>  (you sign in, then pick a patient)

Endpoints are discovered from <iss>/.well-known/smart-configuration, falling back
to the oauth-uris extension in <iss>/metadata (older Epic builds).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request

RESOURCES = ["Patient", "Encounter", "ServiceRequest", "DocumentReference", "Binary", "Condition",
             "MedicationRequest", "AllergyIntolerance", "Observation", "DiagnosticReport", "Procedure"]


def scopes(ehr_launch: bool) -> str:
    custom = os.environ.get("SMART_SCOPES")
    if custom:
        return custom
    ctx = ["launch"] if ehr_launch else ["launch/patient"]
    # SMART v1 scope syntax (Epic's default). Epic grants what the app registration lists either way.
    return " ".join(ctx + ["openid", "fhirUser"] + [f"patient/{r}.read" for r in RESOURCES])


def _fetch_json(url: str, data: bytes | None = None, headers: dict | None = None) -> dict:
    req = urllib.request.Request(url, data=data, headers={"Accept": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{e.code} from {url.split('?')[0]}: {e.read()[:400].decode(errors='replace')}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"Could not reach {url.split('?')[0]}: {e.reason}") from e


def discover(iss: str, fetch=_fetch_json) -> dict:
    iss = iss.rstrip("/")
    try:
        cfg = fetch(f"{iss}/.well-known/smart-configuration")
        if cfg.get("authorization_endpoint") and cfg.get("token_endpoint"):
            return cfg
    except RuntimeError:
        pass
    meta = fetch(f"{iss}/metadata")
    for rest in meta.get("rest", []):
        for ext in rest.get("security", {}).get("extension", []):
            if ext.get("url", "").endswith("oauth-uris"):
                u = {e["url"]: e.get("valueUri") for e in ext.get("extension", [])}
                return {"authorization_endpoint": u.get("authorize"), "token_endpoint": u.get("token")}
    raise RuntimeError(f"{iss} does not advertise SMART endpoints")


def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def authorize_url(cfg: dict, client_id: str, redirect_uri: str, iss: str, launch: str = "") -> tuple[str, dict]:
    """Returns (url to send the browser to, pending-state to keep until the callback)."""
    verifier, challenge = pkce()
    state = secrets.token_urlsafe(24)
    params = {"response_type": "code", "client_id": client_id, "redirect_uri": redirect_uri,
              "scope": scopes(bool(launch)), "state": state, "aud": iss,
              "code_challenge": challenge, "code_challenge_method": "S256"}
    if launch:
        params["launch"] = launch
    sep = "&" if "?" in cfg["authorization_endpoint"] else "?"
    pending = {"state": state, "verifier": verifier, "iss": iss, "token_endpoint": cfg["token_endpoint"],
               "client_id": client_id, "redirect_uri": redirect_uri, "created": time.time()}
    return cfg["authorization_endpoint"] + sep + urllib.parse.urlencode(params), pending


def exchange_code(pending: dict, code: str, fetch=_fetch_json) -> dict:
    """Trade the authorization code for a token. Epic's response carries the launch
    context next to the token: patient, encounter, and sometimes more."""
    body = urllib.parse.urlencode({
        "grant_type": "authorization_code", "code": code, "redirect_uri": pending["redirect_uri"],
        "client_id": pending["client_id"], "code_verifier": pending["verifier"],
    }).encode()
    tok = fetch(pending["token_endpoint"], data=body, headers={"Content-Type": "application/x-www-form-urlencoded"})
    if "access_token" not in tok:
        raise RuntimeError(f"No access token in response: {json.dumps(tok)[:300]}")
    return tok
