"""The context panel: the same 8 rows, in the same order, for every exam.

Labs, meds, allergies, pregnancy and cancer history are read straight from the
chart with simple rules (no model involved), so a value shown here is always a
value that is in the chart. Only "which priors / surgeries are relevant" comes
from the model, and it can only choose by ID from the chart's own lists.
"""
from __future__ import annotations

import re

from .schema import ContextItem, Encounter, IndicationOutput, LabResult

NOT_DOC = "Not documented"

ANTICOAGULANTS = [
    "warfarin", "coumadin", "apixaban", "eliquis", "rivaroxaban", "xarelto", "dabigatran", "pradaxa",
    "edoxaban", "savaysa", "enoxaparin", "lovenox", "heparin", "fondaparinux",
]
ANTIPLATELETS = [
    "aspirin", "clopidogrel", "plavix", "ticagrelor", "brilinta", "prasugrel", "effient",
    "cilostazol", "dipyridamole",
]
CONTRAST_TERMS = ["contrast", "iodinated", "iodine", "iohexol", "omnipaque", "iopamidol", "gadolinium", "gadobutrol"]
CANCER_TERMS = [
    "cancer", "carcinoma", "malignan", "lymphoma", "leukemia", "melanoma", "sarcoma", "myeloma",
    "metasta", "glioblastoma", "adenocarcinoma", "neoplasm",
]
NO_PREG_SURGERY = ["hysterectomy", "bilateral oophorectomy", "bilateral salpingo-oophorectomy"]


def _match(text: str, terms: list[str]) -> bool:
    t = text.lower()
    return any(re.search(r"\b" + re.escape(term), t) for term in terms)


def _latest(labs: list[LabResult], name: str) -> LabResult | None:
    hits = [l for l in labs if l.name.lower() == name.lower()]
    return sorted(hits, key=lambda l: l.resulted_at)[-1] if hits else None


def _fmt(l: LabResult) -> str:
    flag = f" ({l.flag})" if l.flag else ""
    ref = f"  [ref {l.ref_range}]" if l.ref_range else ""
    return f"{l.name} {l.value} {l.unit}".strip() + flag + ref


def build_context(enc: Encounter, out: IndicationOutput | None) -> list[ContextItem]:
    c = enc.chart
    items: list[ContextItem] = []

    # 1. Prior relevant imaging
    by_id = {p.id: p for p in c.prior_imaging}
    ids = [i for i in (out.relevant_prior_imaging_ids if out else []) if i in by_id]
    lines = [f"{by_id[i].date} · {by_id[i].exam}: {by_id[i].impression}" for i in ids]
    if not lines and c.prior_imaging:
        lines = [f"No relevant priors ({len(c.prior_imaging)} other on file)"]
    items.append(ContextItem(label="Prior relevant imaging", lines=lines or ["None on file"]))

    # 2. Anticoagulants / antiplatelets (+ INR / platelets if resulted)
    active = [m for m in c.medications if m.status == "active"]
    ac = [f"{m.name} {m.sig}".strip() for m in active if _match(m.name, ANTICOAGULANTS)]
    ap = [f"{m.name} {m.sig}".strip() for m in active if _match(m.name, ANTIPLATELETS)]
    lines = [f"Anticoagulant: {x}" for x in ac] + [f"Antiplatelet: {x}" for x in ap]
    for lab in ("INR",):
        l = _latest(c.labs, lab)
        if l:
            lines.append(_fmt(l))
    items.append(ContextItem(label="Anticoagulants / antiplatelets", lines=lines or ["None on active med list"],
                             alert=bool(ac or ap)))

    # 3. Creatinine / eGFR
    cr, egfr = _latest(c.labs, "Creatinine"), _latest(c.labs, "eGFR")
    lines = [_fmt(x) for x in (cr, egfr) if x]
    low_egfr = False
    if egfr:
        try:
            low_egfr = float(re.sub(r"[^0-9.]", "", egfr.value)) < 45
        except ValueError:
            pass
    items.append(ContextItem(label="Creatinine / eGFR", lines=lines or [NOT_DOC], alert=low_egfr))

    # 4. WBC / lactate
    wbc, lac = _latest(c.labs, "WBC"), _latest(c.labs, "Lactate")
    lines = [_fmt(x) for x in (wbc, lac) if x]
    items.append(ContextItem(label="WBC / lactate", lines=lines or [NOT_DOC],
                             alert=any(x and x.flag == "H" for x in (wbc, lac))))

    # 5. Pregnancy status
    p = enc.patient
    hcg = _latest(c.labs, "hCG") or _latest(c.labs, "Quantitative hCG")
    no_preg_surg = [s for s in c.surgical_history if _match(s.procedure, NO_PREG_SURGERY)]
    alert = False
    if p.sex == "M":
        lines = ["Not applicable (male)"]
    elif hcg:
        positive = hcg.value.lower().startswith("pos") or hcg.flag in ("H", "A")
        lines = [("PREGNANT: " if positive else "") + _fmt(hcg)]
        alert = positive
    elif no_preg_surg:
        lines = [f"Not applicable (s/p {no_preg_surg[0].procedure.lower()})"]
    elif 12 <= p.age <= 55:
        lines = ["hCG not resulted"]
        alert = True
    else:
        lines = [f"hCG not resulted (age {p.age})"]
    items.append(ContextItem(label="Pregnancy status", lines=lines, alert=alert))

    # 6. Cancer history
    lines = [x for x in c.problem_list if _match(x, CANCER_TERMS)]
    items.append(ContextItem(label="Cancer history", lines=lines or ["None on problem list"], alert=bool(lines)))

    # 7. Relevant surgeries
    by_id = {s.id: s for s in c.surgical_history}
    ids = [i for i in (out.relevant_surgery_ids if out else []) if i in by_id]
    lines = [f"{by_id[i].procedure}" + (f" ({by_id[i].date})" if by_id[i].date else "") for i in ids]
    if not lines and c.surgical_history:
        lines = [f"None relevant ({len(c.surgical_history)} other on file)"]
    items.append(ContextItem(label="Relevant surgeries", lines=lines or ["None on file"]))

    # 8. Contrast allergy
    al = [a for a in c.allergies if _match(a.substance, CONTRAST_TERMS)]
    lines = [f"{a.substance}: {a.reaction}" + (f" ({a.severity})" if a.severity else "") for a in al]
    items.append(ContextItem(label="Contrast allergy", lines=lines or ["None documented"], alert=bool(al)))

    return items
