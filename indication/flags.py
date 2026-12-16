"""Deterministic flags and quote verification."""
from __future__ import annotations

import re

from .schema import Encounter, Flag, IndicationOutput, SourcedFact, VerifiedFact


def _norm(s: str) -> str:
    s = s.lower()
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = s.replace("–", "-").replace("—", "-").replace("°", " ")
    s = re.sub(r"[^a-z0-9%./<>=+'\- ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip(" .")


def source_texts(enc: Encounter) -> dict[str, str]:
    n = enc.scribe_note
    chart = enc.chart
    chart_bits = (
        chart.problem_list
        + [f"{m.name} {m.sig}" for m in chart.medications]
        + [f"{a.substance} {a.reaction}" for a in chart.allergies]
        + [f"{l.name} {l.value} {l.unit}" for l in chart.labs]
        + [f"{p.date} {p.exam} {p.impression}" for p in chart.prior_imaging]
        + [f"{s.procedure} {s.date}" for s in chart.surgical_history]
    )
    return {
        "note": " ".join([n.chief_complaint, n.hpi, n.exam, n.assessment_plan]),
        "transcript": " ".join(t.text for t in enc.transcript),
        "chart": " | ".join(chart_bits),
        "order": f"{enc.order.exam} {enc.order.indication} {enc.order.laterality or ''}",
    }


def verify_facts(enc: Encounter, facts: list[SourcedFact]) -> list[VerifiedFact]:
    texts = {k: _norm(v) for k, v in source_texts(enc).items()}
    everything = " ".join(texts.values())
    out = []
    for f in facts:
        q = _norm(f.quote)
        ok = bool(q) and (q in texts.get(f.source, "") or q in everything)
        out.append(VerifiedFact(**f.model_dump(), verified=ok))
    return out


def compute_flags(enc: Encounter, out: IndicationOutput) -> list[Flag]:
    flags: list[Flag] = []
    order = enc.order

    if out.order_indication_fit == "differs":
        flags.append(Flag(kind="differs_from_order", color="orange", label="Differs from order",
                          detail=f'Order says "{order.indication}". {out.order_fit_explanation}'))
    elif out.order_indication_fit == "nonspecific":
        flags.append(Flag(kind="order_nonspecific", color="gray", label="Order indication nonspecific",
                          detail=f'Order says "{order.indication}". {out.order_fit_explanation}'))

    doc = out.documented_side
    lr = {"left", "right"}
    if order.laterality in lr and doc in lr and order.laterality != doc:
        flags.append(Flag(kind="side_mismatch", color="red", label="Side mismatch",
                          detail=f"Order is {order.laterality.upper()}; note documents {doc.upper()}."))
    elif out.lateralizing_complaint and doc == "not_documented":
        if order.laterality:
            detail = f"Order says {order.laterality.upper()} but the note and transcript never state a side."
        else:
            detail = "Lateralizing complaint, but no side in the order, note, or transcript."
        flags.append(Flag(kind="side_missing", color="yellow", label="Side missing", detail=detail))
    elif out.lateralizing_complaint and doc in lr | {"bilateral"} and not order.laterality:
        flags.append(Flag(kind="side_added", color="blue", label=f"Side from note: {doc}",
                          detail="The order has no side; the side in the indication comes from the note/transcript."))
    return flags
