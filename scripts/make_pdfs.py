"""Render selected synthetic encounters as printable PDF 'chart packets'.

    python scripts/make_pdfs.py            # default set
    python scripts/make_pdfs.py ED-001 ED-009
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from indication.data_source import DATA, JsonFolderSource

DEFAULT = ["ED-001", "ED-002", "ED-003", "ED-009", "ED-012", "UC-016"]


def render(enc, out: Path) -> None:
    ss = getSampleStyleSheet()
    h, b, small = ss["Heading2"], ss["BodyText"], ss["Normal"]
    small.fontSize = 8
    o, n, c = enc.order, enc.scribe_note, enc.chart
    story = [
        Paragraph("SYNTHETIC TEST PATIENT - NOT REAL PHI", ss["Title"]),
        Paragraph(f"{enc.setting} encounter {enc.encounter_id} &middot; MRN {enc.patient.mrn} &middot; "
                  f"{enc.patient.age} y {enc.patient.sex} &middot; arrived {enc.arrived_at.replace('T', ' ')}", b),
        Spacer(1, 8),
        Paragraph("Imaging order", h),
        Table([["Exam", o.exam], ["Laterality", (o.laterality or "none").upper()], ["Indication on order", o.indication],
               ["Ordered", f"{o.ordered_at.replace('T', ' ')} by {o.ordering_provider}"]],
              colWidths=[1.6 * inch, 5.2 * inch],
              style=TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("BACKGROUND", (0, 0), (0, -1), colors.whitesmoke)])),
        Paragraph("Ambient scribe note (Abridge-style)", h),
    ]
    for label, text in [("Chief complaint", n.chief_complaint), ("HPI", n.hpi), ("Exam", n.exam), ("Assessment / Plan", n.assessment_plan)]:
        story.append(Paragraph(f"<b>{label}:</b> {text}", b))
    story.append(Paragraph("Transcript excerpt", h))
    for t in enc.transcript:
        story.append(Paragraph(f"<b>{t.speaker}:</b> {t.text}", b))
    story.append(Paragraph("Chart", h))
    story.append(Paragraph("<b>Problem list:</b> " + ("; ".join(c.problem_list) or "none"), b))
    story.append(Paragraph("<b>Medications:</b> " + ("; ".join(f"{m.name} {m.sig}" for m in c.medications) or "none"), b))
    story.append(Paragraph("<b>Allergies:</b> " + ("; ".join(f"{a.substance} ({a.reaction})" for a in c.allergies) or "NKDA"), b))
    story.append(Paragraph("<b>Surgical history:</b> " + ("; ".join(f"{s.procedure} {s.date}" for s in c.surgical_history) or "none"), b))
    if c.labs:
        story.append(Spacer(1, 6))
        story.append(Table([["Lab", "Value", "Ref", "Flag", "Time"]] +
                           [[l.name, f"{l.value} {l.unit}", l.ref_range, l.flag, l.resulted_at.replace("T", " ")] for l in c.labs],
                           style=TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 8),
                                             ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke)])))
    if c.prior_imaging:
        story.append(Paragraph("Prior imaging", h))
        for p in c.prior_imaging:
            story.append(Paragraph(f"<b>{p.date} {p.exam}:</b> {p.impression}", b))
    SimpleDocTemplate(str(out), pagesize=letter, title=f"Synthetic encounter {enc.encounter_id}",
                      leftMargin=0.7 * inch, rightMargin=0.7 * inch, topMargin=0.6 * inch).build(story)


if __name__ == "__main__":
    src = JsonFolderSource()
    ids = sys.argv[1:] or DEFAULT
    outdir = DATA / "pdfs"
    outdir.mkdir(exist_ok=True)
    for i in ids:
        render(src.get(i), outdir / f"{i}.pdf")
        print("wrote", outdir / f"{i}.pdf")
