"""Epic / FHIR path: Encounter -> FHIR -> Encounter round trip, SMART helpers, CDS Hooks."""
import base64
import hashlib
from urllib.parse import parse_qs, urlparse

import pytest

from ehr import cds_hooks, mock_fhir, smart
from ehr.fhir_source import FhirClient, lab, load_encounter, split_note, to_text
from indication.data_source import JsonFolderSource

SRC = JsonFolderSource()
BASE = "http://test/mock-fhir"
CLIENT = FhirClient(BASE, opener=mock_fhir.opener(BASE))


def _labs(labs):
    def num(v):
        try:
            return f"{float(v):g}"
        except ValueError:
            return v
    return sorted((l.name, num(l.value), l.flag, l.ref_range, l.resulted_at) for l in labs)


@pytest.mark.parametrize("eid", SRC.list_ids())
def test_fhir_round_trip(eid):
    a = SRC.get(eid)
    b, info = load_encounter(CLIENT, eid)
    assert info["order_source"] == "ehr"
    assert b.setting == a.setting and b.arrived_at == a.arrived_at
    assert b.patient == a.patient
    assert b.order == a.order
    assert b.scribe_note == a.scribe_note
    assert b.transcript == a.transcript
    assert b.chart.problem_list == a.chart.problem_list
    assert b.chart.medications == a.chart.medications
    assert b.chart.allergies == a.chart.allergies
    assert _labs(b.chart.labs) == _labs(a.chart.labs)
    assert sorted(p.id for p in b.chart.prior_imaging) == sorted(p.id for p in a.chart.prior_imaging)
    assert b.chart.surgical_history == a.chart.surgical_history


def test_draft_order_override():
    enc, info = load_encounter(CLIENT, "ED-001", order_override={"exam": "CT Head without contrast",
                                                                  "indication": "Head trauma"})
    assert info["order_source"] == "draft" and enc.order.modality == "CT" and enc.order.indication == "Head trauma"


def test_epic_style_note_and_lab_shapes():
    note = split_note(to_text("<p>Chief Complaint: L flank pain</p><p>HPI: 3 hours.</p>"
                              "<p>Physical Exam:</p><p>CVA tenderness</p><p>Assessment and Plan: CT.</p>", "text/html"))
    assert (note.chief_complaint, note.hpi, note.exam, note.assessment_plan) == ("L flank pain", "3 hours.",
                                                                                 "CVA tenderness", "CT.")
    obs = {"code": {"coding": [{"system": "http://loinc.org", "code": "62238-1"}], "text": "eGFR CKD-EPI"},
           "valueQuantity": {"value": 90, "comparator": ">", "unit": "mL/min/1.73m2"},
           "interpretation": [{"coding": [{"code": "N"}]}], "referenceRange": [{"low": {"value": 60}, "high": {"value": 120}}]}
    l = lab(obs)
    assert (l.name, l.value, l.flag, l.ref_range) == ("eGFR", ">90", "", "60-120")


def test_pkce_and_authorize_url():
    cfg = {"authorization_endpoint": "https://ehr/authorize", "token_endpoint": "https://ehr/token"}
    url, pending = smart.authorize_url(cfg, "cid", "http://localhost:8765/callback", "https://ehr/fhir", "L123")
    q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    assert q["launch"] == "L123" and q["aud"] == "https://ehr/fhir" and q["code_challenge_method"] == "S256"
    assert "launch" in q["scope"].split() and "patient/Observation.read" in q["scope"]
    expect = base64.urlsafe_b64encode(hashlib.sha256(pending["verifier"].encode()).digest()).rstrip(b"=").decode()
    assert q["code_challenge"] == expect and q["state"] == pending["state"]


def test_discover_falls_back_to_metadata():
    def fetch(url, **_):
        if url.endswith("smart-configuration"):
            raise RuntimeError("404")
        return {"rest": [{"security": {"extension": [{"url": "http://fhir-registry.smarthealthit.org/StructureDefinition/oauth-uris",
                 "extension": [{"url": "authorize", "valueUri": "https://a"}, {"url": "token", "valueUri": "https://t"}]}]}}]}
    assert smart.discover("https://x/fhir", fetch) == {"authorization_endpoint": "https://a", "token_endpoint": "https://t"}


def _hook(pid, exam, reason, side=None):
    sr = {"resourceType": "ServiceRequest", "id": "draft-1", "code": {"text": exam}, "reasonCode": [{"text": reason}]}
    if side:
        sr["bodySite"] = [{"text": side}]
    return {"hook": "order-sign", "fhirServer": BASE,
            "context": {"patientId": pid, "draftOrders": {"resourceType": "Bundle", "entry": [{"resource": sr}]}}}


def test_cds_hook_card_flags_side_mismatch(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    r = cds_hooks.handle(_hook("ED-003", "US Venous Duplex Lower Extremity, Unilateral", "Leg swelling", "Left"),
                         "http://app", mock_fhir.opener(BASE))
    card = r["cards"][0]
    assert card["indicator"] == "warning" and card["summary"].startswith("Side mismatch")
    assert len(card["summary"]) <= 140
    act = card["suggestions"][0]["actions"][0]
    assert act["type"] == "update" and "right" in act["resource"]["reasonCode"][0]["text"].lower()


def test_cds_hook_ignores_non_order_requests():
    assert cds_hooks.handle({"context": {"patientId": "ED-001"}}, "http://app", mock_fhir.opener(BASE)) == {"cards": []}


def test_draft_order_never_borrows_reference_sentence(monkeypatch):
    from ehr.service import view_dict
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    enc, info = load_encounter(CLIENT, "ED-001", order_override={"exam": "US Pelvis", "indication": "pain"})
    d = view_dict(enc, info, "ED-001")
    assert d["view"] is None and d["error"] == "no_key" and d["context"]
