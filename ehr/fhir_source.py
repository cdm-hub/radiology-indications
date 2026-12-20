"""Read a patient from any FHIR R4 server (Epic, the local mock) into an `Encounter`.

The rest of the pipeline only sees `Encounter`, so the model prompt, flags and
context panel work the same on synthetic JSON and on Epic data.

Mapping (Epic R4 resources -> Encounter):
  Patient                         -> patient (age, sex, MRN)
  ServiceRequest (imaging)        -> order (exam, side, reason for exam)
  DocumentReference + Binary      -> scribe note (latest clinician note) and transcript (if present)
  Condition (problem list)        -> problem_list
  MedicationRequest (active)      -> medications
  AllergyIntolerance              -> allergies
  Observation (laboratory)        -> labs (canonical names via LOINC)
  DiagnosticReport (imaging)      -> prior_imaging (impression = conclusion)
  Procedure                       -> surgical_history
"""
from __future__ import annotations

import base64
import html
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime
from typing import Callable, Optional

from indication.schema import (Allergy, Chart, Encounter, ImagingOrder, LabResult, Medication, Patient,
                               PriorImaging, ScribeNote, Surgery, TranscriptTurn)

from .to_fhir import LAB_LOINC

LOINC_NAME = {v: k for k, v in LAB_LOINC.items()} | {
    # other common eGFR / creatinine / hCG / lactate codes Epic sites use
    "62238-1": "eGFR", "98979-8": "eGFR", "48642-3": "eGFR", "48643-1": "eGFR", "50044-7": "eGFR",
    "38483-4": "Creatinine", "32693-4": "Lactate", "2519-7": "Lactate", "19080-1": "Quantitative hCG",
    "2106-3": "hCG", "2112-1": "hCG", "26478-8": "WBC", "6301-6": "INR", "34714-6": "INR",
}
NAME_PATTERNS = [  # fallback when a lab has no LOINC code we know
    (r"\begfr\b|glomerular", "eGFR"), (r"\bcreat", "Creatinine"), (r"\bwbc\b|white blood", "WBC"),
    (r"lactat", "Lactate"), (r"\binr\b", "INR"), (r"quant.*hcg|hcg.*quant|beta.?hcg", "Quantitative hCG"),
    (r"\bhcg\b|pregnan", "hCG"),
]
MODALITY_PATTERNS = [(r"\bcta?\b|\bct\b|computed tom", "CT"), (r"\bmr[ai]?\b|magnetic", "MR"),
                     (r"\bus\b|ultrasound|sonograph|doppler", "US"), (r"\bxr\b|x-ray|radiograph|\bcr\b", "XR"),
                     (r"\bnm\b|nuclear|\bpet\b", "NM")]


class FhirError(RuntimeError):
    pass


class FhirClient:
    """Tiny read-only FHIR client (standard library only)."""

    def __init__(self, base: str, token: str = "", opener: Optional[Callable[[str, dict], dict]] = None):
        self.base = base.rstrip("/")
        self.token = token
        self._opener = opener  # tests / mock: callable(url, headers) -> parsed JSON

    def _get(self, url: str) -> dict:
        if not url.startswith("http"):
            url = f"{self.base}/{url.lstrip('/')}"
        headers = {"Accept": "application/fhir+json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if self._opener:
            return self._opener(url, headers)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=20) as r:
                body, ctype = r.read(), r.headers.get("Content-Type", "")
        except urllib.error.HTTPError as e:
            raise FhirError(f"{e.code} from {url.split('?')[0]}: {e.read()[:300].decode(errors='replace')}") from e
        except urllib.error.URLError as e:
            raise FhirError(f"Could not reach {url.split('?')[0]}: {e.reason}") from e
        if "json" in ctype or body[:1] in (b"{", b"["):
            return json.loads(body or b"{}")
        return {"_raw": body.decode(errors="replace"), "contentType": ctype}

    def read(self, rtype: str, rid: str) -> dict:
        return self._get(f"{rtype}/{urllib.parse.quote(rid)}")

    def search(self, rtype: str, max_pages: int = 5, **params) -> list[dict]:
        """Search and follow `next` links. Epic returns OperationOutcome entries for
        "no results" or unsupported params; those are skipped. A 4xx on an optional
        resource type returns [] so a missing API permission doesn't break the page."""
        url = f"{rtype}?{urllib.parse.urlencode({(k if k.startswith('_') else k.replace('_', '-')): v for k, v in params.items()})}"
        out: list[dict] = []
        try:
            for _ in range(max_pages):
                b = self._get(url)
                out += [e["resource"] for e in b.get("entry", [])
                        if e.get("resource", {}).get("resourceType") == rtype]
                nxt = [l["url"] for l in b.get("link", []) if l.get("relation") == "next"]
                if not nxt:
                    break
                url = nxt[0]
        except FhirError:
            if not out:
                return []
        return out

    def binary_text(self, url: str) -> str:
        """Fetch a note body. Epic serves Binary as raw HTML/RTF/text when asked with
        Accept: text/*, or as a FHIR Binary with base64 `data`; handle both."""
        if url.startswith("http") and not url.startswith(self.base):
            return ""
        d = self._get(url)
        if isinstance(d, dict) and "data" in d:
            raw = base64.b64decode(d["data"]).decode(errors="replace")
            return to_text(raw, d.get("contentType", ""))
        return to_text(str(d.get("_raw", "")), d.get("contentType", "text/html"))


# ----------------------------------------------------------------------------- helpers
def to_text(raw: str, ctype: str) -> str:
    if "rtf" in ctype or raw.lstrip().startswith("{\\rtf"):
        raw = re.sub(r"\\par[d]?\b", "\n", raw)
        raw = re.sub(r"\\[a-z]+-?\d* ?|[{}]", "", raw)
        return raw.strip()
    if "html" in ctype or re.search(r"<(p|div|br|h\d|body)\b", raw, re.I):
        raw = re.sub(r"(?is)<(script|style).*?</\1>", "", raw)
        raw = re.sub(r"(?i)<br\s*/?>|</(p|div|h\d|li|tr)>", "\n", raw)
        raw = html.unescape(re.sub(r"<[^>]+>", "", raw))
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", raw)).strip()


def cc_text(cc: Optional[dict]) -> str:
    if not cc:
        return ""
    if cc.get("text"):
        return cc["text"]
    for c in cc.get("coding", []):
        if c.get("display"):
            return c["display"]
    return ""


def codes(cc: Optional[dict]) -> set[str]:
    return {c.get("code", "") for c in (cc or {}).get("coding", [])}


def _cats(r: dict) -> str:
    cats = r.get("category", [])
    cats = cats if isinstance(cats, list) else [cats]
    return " ".join(cc_text(c) + " " + " ".join(codes(c)) for c in cats).lower()


def _date(s: str) -> str:
    return (s or "")[:10]


def _dt(s: str) -> str:
    return (s or "")[:16]


def _age(birth: str, on: str) -> int:
    try:
        b = date.fromisoformat(birth[:10])
        d = date.fromisoformat(on[:10]) if on else date.today()
    except ValueError:
        return 0
    return d.year - b.year - ((d.month, d.day) < (b.month, b.day))


def _side(text: str) -> Optional[str]:
    t = f" {text.lower()} "
    if re.search(r"\b(bilat|bilateral|both)\b", t):
        return "bilateral"
    l, r = bool(re.search(r"\b(left|lt|l)\b", t)), bool(re.search(r"\b(right|rt|r)\b", t))
    return "left" if l and not r else "right" if r and not l else None


def modality_of(exam: str) -> str:
    for pat, m in MODALITY_PATTERNS:
        if re.search(pat, exam.lower()):
            return m
    return ""


def lab_name(obs: dict) -> str:
    for c in codes(obs.get("code")):
        if c in LOINC_NAME:
            return LOINC_NAME[c]
    t = cc_text(obs.get("code"))
    for pat, name in NAME_PATTERNS:
        if re.search(pat, t.lower()):
            return name
    return t


def _num(v: float) -> str:
    return f"{v:g}" if abs(v) < 1e6 else str(v)


def lab(obs: dict) -> Optional[LabResult]:
    name = lab_name(obs)
    if not name:
        return None
    unit = ""
    if "valueQuantity" in obs:
        q = obs["valueQuantity"]
        if q.get("value") is None:
            return None
        value = q.get("comparator", "") + _num(q["value"])
        unit = q.get("unit") or q.get("code") or ""
    elif "valueString" in obs:
        value = obs["valueString"]
    elif "valueCodeableConcept" in obs:
        value = cc_text(obs["valueCodeableConcept"])
    else:
        return None
    rr = (obs.get("referenceRange") or [{}])[0]
    ref = rr.get("text") or (
        f"{_num(rr['low']['value'])}-{_num(rr['high']['value'])}"
    if rr.get("low", {}).get("value") is not None and rr.get("high", {}).get("value") is not None else "")
    flag = ""
    for c in codes((obs.get("interpretation") or [{}])[0]):
        flag = {"H": "H", "HH": "H", "HU": "H", "L": "L", "LL": "L", "LU": "L", "A": "A", "AA": "A",
                "POS": "A"}.get(c.upper(), flag)
    return LabResult(name=name, value=value, unit=unit, ref_range=ref, flag=flag,
                     resulted_at=_dt(obs.get("effectiveDateTime") or obs.get("issued", "")))


SECTION_RE = {
    "chief_complaint": r"chief complaint|^cc\b|reason for visit",
    "hpi": r"history of present illness|^hpi\b|^history\b|subjective",
    "exam": r"physical exam|^exam\b|^pe\b|objective",
    "assessment_plan": r"assessment|^plan\b|medical decision|^mdm\b|impression|ed course",
}


def split_note(text: str) -> ScribeNote:
    """Split a note into the four sections by its headings. Anything we can't place
    goes into hpi, so no text is lost."""
    sec = {k: [] for k in SECTION_RE}
    cur = "hpi"
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        head = re.match(r"^([A-Za-z /&]{2,40})(:)", s) or re.match(r"^([A-Za-z /&]{2,40})()$", s)
        hit = None
        if head:
            label = head.group(1).strip().lower()
            for k, pat in SECTION_RE.items():
                # a bare line counts as a heading only if it is just the heading words
                if re.search(pat, label) and (head.group(2) or len(label.split()) <= 4 and re.fullmatch(
                        r"(chief complaint|cc|reason for visit|history of present illness|hpi|history|subjective|"
                        r"physical exam(ination)?|exam|pe|objective|assessment( and | & | ?/ ?)?(plan)?|plan|"
                        r"medical decision making|mdm|impression|ed course)", label)):
                    hit = k
                    break
        if hit:
            cur = hit
            rest = s[head.end():].strip()
            if rest:
                sec[cur].append(rest)
        else:
            sec[cur].append(s)
    j = {k: " ".join(v) for k, v in sec.items()}
    return ScribeNote(**j)


def parse_transcript(text: str) -> list[TranscriptTurn]:
    turns = []
    for line in text.splitlines():
        m = re.match(r"^\s*([A-Za-z][\w .]{0,20}):\s*(.+)$", line)
        if m:
            turns.append(TranscriptTurn(speaker=m.group(1).strip(), text=m.group(2).strip()))
        elif turns and line.strip():
            turns[-1].text += " " + line.strip()
    return turns


def _is_imaging_sr(sr: dict) -> bool:
    cat = _cats(sr)
    return ("imaging" in cat or "363679005" in cat or "radiology" in cat
            or bool(modality_of(cc_text(sr.get("code")))))


# ----------------------------------------------------------------------------- main mapping
def load_encounter(client: FhirClient, patient_id: str, encounter_id: str = "",
                   order_id: str = "", order_override: Optional[dict] = None) -> tuple[Encounter, dict]:
    """Build an Encounter for one patient. Returns (encounter, info) where info lists
    what was found, so the page can say e.g. "no imaging order on file"."""
    pt = client.read("Patient", patient_id)
    info: dict = {"patient_name": " ".join(
        (pt.get("name") or [{}])[0].get("given", []) + [(pt.get("name") or [{}])[0].get("family", "")]).strip()
        or (pt.get("name") or [{}])[0].get("text", "")}

    # --- the imaging order
    srs = [r for r in client.search("ServiceRequest", patient=patient_id) if _is_imaging_sr(r)]
    sr = next((r for r in srs if r.get("id") == order_id), None) if order_id else None
    if sr is None and srs:
        active = [r for r in srs if r.get("status") in ("active", "draft", None)] or srs
        sr = sorted(active, key=lambda r: r.get("authoredOn", ""))[-1]
    info["orders"] = [{"id": r.get("id"), "exam": cc_text(r.get("code")), "date": _date(r.get("authoredOn", ""))}
                      for r in srs]
    if order_override:
        exam = order_override.get("exam", "")
        order = ImagingOrder(order_id=order_override.get("order_id", "draft"), exam=exam,
                             modality=modality_of(exam) or "CT", laterality=order_override.get("laterality") or _side(exam),
                             indication=order_override.get("indication", ""),
                             ordered_at=datetime.now().isoformat(timespec="minutes"),
                             ordering_provider=order_override.get("provider", ""))
        info["order_source"] = "draft"
    elif sr:
        exam = cc_text(sr.get("code"))
        mod = next((e.get("valueString") for e in sr.get("extension", []) if e.get("url") == "urn:radind:modality"), "")
        site = " ".join(cc_text(b) for b in sr.get("bodySite", []))
        reason = "; ".join(filter(None, [cc_text(c) for c in sr.get("reasonCode", [])]
                                  + [r.get("display", "") for r in sr.get("reasonReference", [])]))
        order = ImagingOrder(order_id=sr.get("id", ""), exam=exam, modality=mod or modality_of(exam) or "XR",
                             laterality=_side(site) or _side(exam), indication=reason or "(none given)",
                             ordered_at=_dt(sr.get("authoredOn", "")),
                             ordering_provider=(sr.get("requester") or {}).get("display", ""))
        info["order_source"] = "ehr"
    else:
        order = ImagingOrder(order_id="none", exam="(no imaging order found)", modality="",
                             indication="(none)", ordered_at="", ordering_provider="")
        info["order_source"] = "none"

    # --- encounter / setting
    enc_res = client.read("Encounter", encounter_id) if encounter_id else None
    if enc_res is None:
        encs = client.search("Encounter", patient=patient_id, _count=10)
        enc_res = sorted(encs, key=lambda e: (e.get("period") or {}).get("start", ""))[-1] if encs else {}
    cls = (enc_res.get("class") or {})
    cls = cls[0] if isinstance(cls, list) and cls else cls
    setting = "Urgent Care" if re.search(r"urgent", json.dumps(enc_res.get("type", "")).lower()) else "ED"
    arrived = _dt((enc_res.get("period") or {}).get("start", "")) or order.ordered_at
    info["encounter_class"] = (cls or {}).get("code", "") if isinstance(cls, dict) else ""

    # --- notes: latest clinician note (+ ambient transcript if one is filed)
    docs = client.search("DocumentReference", patient=patient_id, category="clinical-note")
    docs = sorted(docs, key=lambda d: d.get("date", ""), reverse=True)
    note_text, tx_text, note_meta = "", "", {}
    for d in docs:
        kind = cc_text(d.get("type")).lower()
        att = next((c["attachment"] for c in d.get("content", [])
                    if "html" in c.get("attachment", {}).get("contentType", "")), None) or \
            next((c["attachment"] for c in d.get("content", []) if c.get("attachment", {}).get("url")), None)
        if not att:
            continue
        if "transcript" in kind and not tx_text:
            tx_text = client.binary_text(att["url"])
        elif "transcript" not in kind and not note_text:
            note_text = client.binary_text(att["url"])
            note_meta = {"type": cc_text(d.get("type")), "date": _dt(d.get("date", ""))}
        if note_text and tx_text:
            break
    info["note"] = note_meta
    note = split_note(note_text) if note_text else ScribeNote(chief_complaint="", hpi="(no clinician note found)",
                                                             exam="", assessment_plan="")

    # --- chart
    probs = [cc_text(c.get("code")) for c in client.search("Condition", patient=patient_id, category="problem-list-item")
             if "inactive" not in json.dumps(c.get("clinicalStatus", "")) and "resolved" not in json.dumps(c.get("clinicalStatus", ""))]
    meds = []
    for m in client.search("MedicationRequest", patient=patient_id, status="active"):
        name = cc_text(m.get("medicationCodeableConcept")) or (m.get("medicationReference") or {}).get("display", "")
        if name:
            meds.append(Medication(name=name, sig=((m.get("dosageInstruction") or [{}])[0]).get("text", ""),
                                   status={"on-hold": "held", "stopped": "discontinued"}.get(m.get("status"), "active")))
    allergies = []
    for a in client.search("AllergyIntolerance", patient=patient_id):
        rx = (a.get("reaction") or [{}])[0]
        allergies.append(Allergy(substance=cc_text(a.get("code")) or "(unnamed)",
                                 reaction=", ".join(cc_text(m) for m in rx.get("manifestation", [])),
                                 severity=rx.get("severity", "") or a.get("criticality", "")))
    labs = [l for l in (lab(o) for o in client.search("Observation", patient=patient_id, category="laboratory",
                                                       _count=200, _sort="-date")) if l]
    priors = []
    # Epic's category values for imaging vary by site; search all reports and keep imaging ones here
    for r in client.search("DiagnosticReport", patient=patient_id):
        cat = _cats(r)
        if not (re.search(r"imaging|radiology|\brad\b|lp29684-5", cat) or modality_of(cc_text(r.get("code")))):
            continue
        if r.get("id") == order.order_id:
            continue
        imp = r.get("conclusion") or ""
        if not imp:
            for f in r.get("presentedForm", []):
                if f.get("url"):
                    imp = client.binary_text(f["url"])[:1200]
                    break
        priors.append(PriorImaging(id=r.get("id", ""), date=_date(r.get("effectiveDateTime") or r.get("issued", "")),
                                   exam=cc_text(r.get("code")), impression=imp or "(no impression on file)"))
    priors.sort(key=lambda p: p.date, reverse=True)
    surgeries = [Surgery(id=p.get("id", ""), procedure=cc_text(p.get("code")),
                         date=_date(p.get("performedDateTime") or (p.get("performedPeriod") or {}).get("start", "")))
                 for p in client.search("Procedure", patient=patient_id)
                 if p.get("status", "completed") == "completed" and cc_text(p.get("code"))]

    mrn = next((i.get("value") for i in pt.get("identifier", [])
                if "MR" in codes(i.get("type")) or "mrn" in cc_text(i.get("type")).lower()), "") or pt.get("id", "")
    sex = {"female": "F", "male": "M"}.get(pt.get("gender", ""), "X")
    enc = Encounter(
        encounter_id=f"{patient_id}:{order.order_id}", setting=setting, arrived_at=arrived,
        patient=Patient(mrn=mrn, age=_age(pt.get("birthDate", ""), arrived), sex=sex),
        order=order, scribe_note=note, transcript=parse_transcript(tx_text) if tx_text else [],
        chart=Chart(problem_list=[p for p in probs if p], medications=meds, allergies=allergies, labs=labs,
                    prior_imaging=priors, surgical_history=surgeries),
    )
    return enc, info
