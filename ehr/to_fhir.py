"""Turn a synthetic Encounter into FHIR R4 resources.

Used by the local mock FHIR server (so the full SMART + FHIR path can be tried
without Epic) and by the round-trip tests (Encounter -> FHIR -> Encounter).
Resource shapes follow what Epic returns for the same data where it matters
(Binary note content, category codes, LOINC lab codes).
"""
from __future__ import annotations

import base64
import html
import re
from datetime import date

from indication.schema import Encounter

# canonical lab name -> LOINC code (the reverse map lives in fhir_source.py)
LAB_LOINC = {
    "Creatinine": "2160-0", "eGFR": "33914-3", "WBC": "6690-2", "Lactate": "2524-7",
    "Quantitative hCG": "21198-7", "hCG": "2106-3", "INR": "6301-6", "Hemoglobin": "718-7",
    "Platelets": "777-3", "D-dimer": "48065-7", "Lipase": "3040-3", "Troponin": "6598-7",
}
SEX = {"F": "female", "M": "male", "X": "other"}
SECTION_TITLES = [("chief_complaint", "Chief Complaint"), ("hpi", "History of Present Illness"),
                  ("exam", "Physical Exam"), ("assessment_plan", "Assessment and Plan")]


def _b64(s: str) -> str:
    return base64.b64encode(s.encode()).decode()


def _cc(text: str, system: str = "", code: str = "") -> dict:
    cc = {"text": text}
    if code:
        cc["coding"] = [{"system": system, "code": code, "display": text}]
    return cc


def _birth_date(age: int, on: str) -> str:
    y = int(on[:4]) - age
    return date(y, 1, 1).isoformat()


def note_html(enc: Encounter) -> str:
    n = enc.scribe_note
    parts = [f"<h3>{t}</h3><p>{html.escape(getattr(n, k))}</p>" for k, t in SECTION_TITLES if getattr(n, k)]
    return "<html><body>" + "".join(parts) + "</body></html>"


def encounter_to_fhir(enc: Encounter) -> list[dict]:
    pid = enc.encounter_id.replace("_", "-")
    ref = {"reference": f"Patient/{pid}"}
    eref = {"reference": f"Encounter/{pid}-enc"}
    o, ch = enc.order, enc.chart
    res: list[dict] = [
        {"resourceType": "Patient", "id": pid, "gender": SEX[enc.patient.sex],
         "birthDate": _birth_date(enc.patient.age, enc.arrived_at),
         "identifier": [{"type": {"coding": [{"code": "MR"}], "text": "MRN"}, "value": enc.patient.mrn}],
         "name": [{"text": f"Synthetic {enc.encounter_id}", "family": "Synthetic", "given": [enc.encounter_id]}]},
        {"resourceType": "Encounter", "id": f"{pid}-enc", "status": "in-progress", "subject": ref,
         "class": {"code": "EMER" if enc.setting == "ED" else "AMB", "display": enc.setting},
         "type": [{"text": enc.setting}], "period": {"start": enc.arrived_at}},
    ]
    sr = {"resourceType": "ServiceRequest", "id": o.order_id, "status": "active", "intent": "order",
          "subject": ref, "encounter": eref, "authoredOn": o.ordered_at,
          "category": [{"coding": [{"system": "http://snomed.info/sct", "code": "363679005", "display": "Imaging"}],
                        "text": "Imaging"}],
          "code": {"text": o.exam}, "reasonCode": [{"text": o.indication}],
          "requester": {"display": o.ordering_provider},
          "extension": [{"url": "urn:radind:modality", "valueString": o.modality}]}
    if o.laterality:
        sr["bodySite"] = [{"text": o.laterality.capitalize()}]
    res.append(sr)

    res += [
        {"resourceType": "Binary", "id": f"{pid}-note", "contentType": "text/html", "data": _b64(note_html(enc))},
        {"resourceType": "DocumentReference", "id": f"{pid}-noteref", "status": "current", "subject": ref,
         "date": o.ordered_at, "type": {"text": "ED Provider Note"},
         "category": [{"coding": [{"code": "clinical-note"}], "text": "Clinical Note"}],
         "context": {"encounter": [eref]},
         "content": [{"attachment": {"contentType": "text/html", "url": f"Binary/{pid}-note"}}]},
    ]
    if enc.transcript:
        txt = "\n".join(f"{t.speaker}: {t.text}" for t in enc.transcript)
        res += [
            {"resourceType": "Binary", "id": f"{pid}-tx", "contentType": "text/plain", "data": _b64(txt)},
            {"resourceType": "DocumentReference", "id": f"{pid}-txref", "status": "current", "subject": ref,
             "date": o.ordered_at, "type": {"text": "Ambient Transcript"},
             "category": [{"coding": [{"code": "clinical-note"}], "text": "Clinical Note"}],
             "context": {"encounter": [eref]},
             "content": [{"attachment": {"contentType": "text/plain", "url": f"Binary/{pid}-tx"}}]},
        ]
    for i, p in enumerate(ch.problem_list):
        res.append({"resourceType": "Condition", "id": f"{pid}-cond{i}", "subject": ref, "code": {"text": p},
                    "category": [{"coding": [{"code": "problem-list-item"}]}],
                    "clinicalStatus": {"coding": [{"code": "active"}]}})
    for i, m in enumerate(ch.medications):
        res.append({"resourceType": "MedicationRequest", "id": f"{pid}-med{i}", "subject": ref,
                    "status": {"active": "active", "held": "on-hold", "discontinued": "stopped"}[m.status],
                    "intent": "order", "medicationCodeableConcept": {"text": m.name},
                    "dosageInstruction": [{"text": m.sig}] if m.sig else []})
    for i, a in enumerate(ch.allergies):
        r = {"resourceType": "AllergyIntolerance", "id": f"{pid}-alg{i}", "patient": ref, "code": {"text": a.substance}}
        if a.reaction:
            r["reaction"] = [{"manifestation": [{"text": a.reaction}]}]
        if a.severity:
            r["reaction"] = r.get("reaction", [{"manifestation": []}])
            r["reaction"][0]["severity"] = a.severity
        res.append(r)
    for i, l in enumerate(ch.labs):
        r = {"resourceType": "Observation", "id": f"{pid}-lab{i}", "status": "final", "subject": ref,
             "category": [{"coding": [{"code": "laboratory"}], "text": "Laboratory"}],
             "code": _cc(l.name, "http://loinc.org", LAB_LOINC.get(l.name, "")),
             "effectiveDateTime": l.resulted_at}
        m = re.fullmatch(r"\s*([<>]=?)?\s*([\d,]*\.?\d+)\s*", l.value)
        if m:
            r["valueQuantity"] = {"value": float(m.group(2).replace(",", "")), "unit": l.unit}
            if m.group(1):
                r["valueQuantity"]["comparator"] = m.group(1)
        else:
            r["valueString"] = l.value
        if l.ref_range:
            r["referenceRange"] = [{"text": l.ref_range}]
        if l.flag:
            r["interpretation"] = [{"coding": [{"code": l.flag}]}]
        res.append(r)
    for p in ch.prior_imaging:
        res.append({"resourceType": "DiagnosticReport", "id": p.id, "status": "final", "subject": ref,
                    "category": [{"coding": [{"code": "RAD"}], "text": "Imaging"}],
                    "code": {"text": p.exam}, "effectiveDateTime": p.date, "conclusion": p.impression})
    for s in ch.surgical_history:
        r = {"resourceType": "Procedure", "id": s.id, "status": "completed", "subject": ref,
             "code": {"text": s.procedure},
             "category": {"coding": [{"code": "387713003"}], "text": "Surgical procedure"}}
        if s.date:
            r["performedDateTime"] = s.date
        res.append(r)
    return res
