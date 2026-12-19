"""A small in-memory FHIR R4 server holding the 20 synthetic cases.

It lets you try the whole Epic path (SMART launch -> FHIR reads -> indication)
on your own machine before an Epic client ID is ready, and it backs the tests.
Served by the cockpit at /mock-fhir. Supports: read by id, search by patient
(+ loose category/status filters), and a fake SMART authorize/token pair that
approves instantly.
"""
from __future__ import annotations

import json
from functools import lru_cache
from urllib.parse import parse_qs, urlparse

from indication.data_source import JsonFolderSource

from .to_fhir import encounter_to_fhir


@lru_cache(maxsize=1)
def store() -> dict:
    """{patient_id: [resources]} plus a global {(type, id): resource} index for reads."""
    by_pt, index = {}, {}
    src = JsonFolderSource()
    for eid in src.list_ids():
        res = encounter_to_fhir(src.get(eid))
        pid = res[0]["id"]
        by_pt[pid] = res
        for r in res:
            if r["resourceType"] in ("Patient", "Encounter", "Binary", "ServiceRequest", "DocumentReference"):
                index[(r["resourceType"], r["id"])] = r
    return {"by_patient": by_pt, "index": index}


def _subject(r: dict) -> str:
    ref = (r.get("subject") or r.get("patient") or {}).get("reference", "")
    return ref.split("/", 1)[-1]


def _bundle(rs: list[dict]) -> dict:
    return {"resourceType": "Bundle", "type": "searchset", "total": len(rs),
            "entry": [{"resource": r, "search": {"mode": "match"}} for r in rs]}


def _cat_match(r: dict, want: str) -> bool:
    cats = r.get("category", [])
    cats = cats if isinstance(cats, list) else [cats]
    blob = json.dumps(cats).lower()
    aliases = {"imaging": ["imaging", "rad"], "laboratory": ["laboratory"], "clinical-note": ["clinical-note"],
               "problem-list-item": ["problem-list-item"]}
    return any(a in blob for a in aliases.get(want, [want.lower()]))


def handle(path: str) -> tuple[int, dict]:
    """path is everything after /mock-fhir, e.g. '/Observation?patient=ED-001'."""
    u = urlparse(path)
    q = {k: v[0] for k, v in parse_qs(u.query).items()}
    parts = [p for p in u.path.split("/") if p]
    s = store()
    if parts == ["metadata"]:
        return 200, {"resourceType": "CapabilityStatement", "status": "active", "fhirVersion": "4.0.1",
                     "kind": "instance", "format": ["json"]}
    if len(parts) == 2:
        r = s["index"].get((parts[0], parts[1]))
        return (200, r) if r else (404, {"resourceType": "OperationOutcome",
                                         "issue": [{"severity": "error", "code": "not-found"}]})
    if len(parts) == 1:
        rtype = parts[0]
        pid = q.get("patient") or q.get("subject", "").split("/")[-1]
        pool = s["by_patient"].get(pid, []) if pid else [r for rs in s["by_patient"].values() for r in rs]
        rs = [r for r in pool if r["resourceType"] == rtype and (not pid or _subject(r) == pid or r["id"] == pid)]
        if "category" in q:
            rs = [r for r in rs if _cat_match(r, q["category"])]
        if "status" in q:
            rs = [r for r in rs if r.get("status") in q["status"].split(",")]
        if rtype == "Patient" and "name" in q:
            rs = [r for r in rs if q["name"].lower() in json.dumps(r.get("name")).lower()]
        return 200, _bundle(rs)
    return 404, {"resourceType": "OperationOutcome", "issue": [{"severity": "error", "code": "not-supported"}]}


def opener(base: str):
    """FhirClient opener that answers from this mock without HTTP (for tests)."""
    def _open(url: str, headers: dict) -> dict:
        code, body = handle(url[len(base):])
        if code >= 400:
            from .fhir_source import FhirError
            raise FhirError(f"{code} {url}")
        return body
    return _open


def patients() -> list[dict]:
    out = []
    for pid, rs in store()["by_patient"].items():
        sr = next(r for r in rs if r["resourceType"] == "ServiceRequest")
        out.append({"id": pid, "exam": sr["code"]["text"], "reason": sr["reasonCode"][0]["text"]})
    return out
