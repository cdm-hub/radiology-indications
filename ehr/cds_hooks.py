"""CDS Hooks service: suggest the indication while the clinician is placing the order.

Epic (and https://sandbox.cds-hooks.org) call this on `order-select` / `order-sign`
with the draft ServiceRequest. We read the chart through the FHIR server the hook
hands us, write the sentence, and return one card:
  * summary: the sentence (cut to 140 chars, the spec's limit) or the main warning
  * a suggestion that replaces the order's reason for exam with the sentence
  * a link that opens the full view (SMART app) for the radiologist / clinician
"""
from __future__ import annotations

import os
import uuid

from .fhir_source import FhirClient, _is_imaging_sr, _side, cc_text, load_encounter
from .service import view_dict

SERVICE_ID = "radiology-indication"
DISCOVERY = {"services": [
    {"hook": "order-sign", "id": SERVICE_ID, "title": "Radiology indication",
     "description": "Writes a one-sentence indication for an imaging order from today's note and chart, "
                    "and flags a side or problem mismatch with the order.",
     "prefetch": {"patient": "Patient/{{context.patientId}}"}},
    {"hook": "order-select", "id": SERVICE_ID + "-select", "title": "Radiology indication (on select)",
     "description": "Same as order-sign, fired when an imaging order is picked.",
     "prefetch": {"patient": "Patient/{{context.patientId}}"}},
]}


def _imaging_draft(ctx: dict) -> dict | None:
    srs = [e.get("resource", {}) for e in (ctx.get("draftOrders") or {}).get("entry", [])]
    srs = [r for r in srs if r.get("resourceType") == "ServiceRequest" and _is_imaging_sr(r)]
    sel = set(ctx.get("selections") or [])  # order-select: only the order(s) just picked
    if sel:
        srs = [r for r in srs if f"ServiceRequest/{r.get('id')}" in sel] or srs
    return srs[0] if srs else None


def handle(req: dict, app_url: str, mock_opener=None) -> dict:
    ctx = req.get("context", {})
    draft = _imaging_draft(ctx)
    pid = ctx.get("patientId", "")
    if not draft or not pid or not req.get("fhirServer"):
        return {"cards": []}
    token = (req.get("fhirAuthorization") or {}).get("access_token", "")
    client = FhirClient(req["fhirServer"], token, opener=mock_opener)
    exam = cc_text(draft.get("code"))
    override = {"order_id": draft.get("id", "draft"), "exam": exam,
                "laterality": _side(" ".join(cc_text(b) for b in draft.get("bodySite", []))) or _side(exam),
                "indication": "; ".join(cc_text(c) for c in draft.get("reasonCode", [])) or "(none given)"}
    enc, info = load_encounter(client, pid, ctx.get("encounterId", ""), order_override=override)
    mock_case = pid if mock_opener else ""
    if mock_case and any(o["exam"] == exam for o in info.get("orders", [])):
        info["order_source"] = "ehr"  # same exam as the synthetic case's order: its reference output fits
    d = view_dict(enc, info, mock_case)
    v = d["view"]
    if not v:
        msg = "Add an Anthropic API key to the indication service." if d["error"] == "no_key" else d["error"]
        return {"cards": [{"uuid": str(uuid.uuid4()), "summary": "Indication not available",
                           "indicator": "info", "detail": msg[:500], "source": {"label": "Radiology indication"}}]}
    sentence = v["output"]["indication"]
    flags = [f for f in v["flags"] if f["kind"] != "order_nonspecific"]
    warn = [f for f in flags if f["kind"] in ("side_mismatch", "differs_from_order", "side_missing")]
    summary = (warn[0]["label"] + ": " + warn[0]["detail"]) if warn else "Suggested indication: " + sentence
    detail = f"**Suggested indication**\n\n{sentence}"
    if flags:
        detail += "\n\n" + "\n".join(f"- **{f['label']}**: {f['detail']}" for f in flags)
    new_sr = dict(draft)
    new_sr["reasonCode"] = [{"text": sentence}]
    card = {
        "uuid": str(uuid.uuid4()), "summary": summary[:140], "indicator": "warning" if warn else "info",
        "detail": detail, "source": {"label": "Radiology indication"
                                     + (" (reference output)" if v["output_origin"] == "reference" else "")},
        "selectionBehavior": "at-most-one",
        "suggestions": [{"label": "Use this indication", "uuid": str(uuid.uuid4()), "isRecommended": True,
                         "actions": [{"type": "update", "description": "Replace reason for exam",
                                      "resource": new_sr}]}],
        "links": [{"label": "Open full view", "url": f"{app_url}/launch", "type": "smart"}],
    }
    return {"cards": [card]}
