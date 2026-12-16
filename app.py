"""Radiologist worklist view for tailored clinical indications.

Run:  streamlit run app.py
"""
from __future__ import annotations

import html
import os

import streamlit as st
from dotenv import load_dotenv

from indication.data_source import LIVE, REFERENCE, JsonFolderSource
from indication.pipeline import build_view
from indication.schema import StudyView

load_dotenv()
st.set_page_config(page_title="Tailored Indications", page_icon="🩻", layout="wide", initial_sidebar_state="collapsed")

FLAG_STYLE = {
    "orange": ("#7a3e00", "#ffb357"),
    "red": ("#6b0f14", "#ff6b6b"),
    "yellow": ("#5c4d00", "#ffe066"),
    "blue": ("#0b3a66", "#7cc0ff"),
    "gray": ("#2c313c", "#b8bfcc"),
}
FLAG_ICON = {"differs_from_order": "🟠", "side_mismatch": "🔴", "side_missing": "🟡", "side_added": "🔵", "order_nonspecific": ""}

CSS = """
<style>
.block-container {padding-top: 3rem;}
.hdr {font-size: 0.95rem; color: #9aa4b5; margin-bottom: .2rem;}
.exam {font-size: 1.35rem; font-weight: 700; color: #f2f2f2;}
.ind-box {background:#13233a; border-left: 6px solid #4da3ff; border-radius: 6px;
          padding: 14px 18px; margin: 10px 0 6px 0;}
.ind-label {font-size: .72rem; letter-spacing: .08em; color:#8fb8e8; text-transform: uppercase;}
.ind-text {font-size: 1.32rem; line-height: 1.45; color: #ffffff; font-weight: 500;}
.origin {font-size:.72rem; color:#8a93a3; margin-top:6px;}
.ordered {font-size: .9rem; color:#9aa4b5; margin: 4px 0 10px 0;}
.ordered s {color:#c08080;}
.chip {display:inline-block; padding: 3px 10px; margin: 2px 6px 2px 0; border-radius: 12px;
       font-size: .85rem; font-weight: 600; border: 1px solid;}
.ctx-grid {display:grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-top: 6px;}
.ctx {background:#1a1f2b; border-radius:6px; padding:8px 12px; min-height: 64px; border-left: 4px solid #2c313c;}
.ctx.alert {border-left-color:#ffb357; background:#2a2116;}
.ctx-label {font-size:.72rem; letter-spacing:.06em; text-transform:uppercase; color:#8a93a3; margin-bottom:3px;}
.ctx-line {font-size:.88rem; color:#e6e6e6; line-height:1.35;}
.ctx-none {font-size:.88rem; color:#6b7380; font-style: italic;}
.ok {color:#5fd38d;} .bad {color:#ff6b6b;}
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)

e = html.escape
source = JsonFolderSource()

# ------------------------------------------------------------------ sidebar
with st.sidebar:
    st.header("Settings")
    has_key = bool(os.environ.get("ANTHROPIC_API_KEY"))
    mode = st.radio(
        "Indication source",
        ["Demo (reference outputs)", "Live (Claude)"],
        index=0,
        help="Demo shows pre-written reference outputs and needs no API key. Live calls Claude.",
    )
    live = mode.startswith("Live")
    model = st.text_input("Model", os.environ.get("INDICATION_MODEL", "claude-opus-5-5"), disabled=not live)
    if live and not has_key:
        st.info("Live mode needs Claude API access: run `ant auth login` once, or put ANTHROPIC_API_KEY in a .env file (see README).")
    st.caption(
        "All patients are synthetic. Flags, quote checks, and the context panel are computed by rules; "
        "only the sentence, side, order fit, and relevant priors come from the model."
    )


def get_view(eid: str) -> StudyView | None:
    enc = source.get(eid)
    if live:
        d = LIVE.get(eid)
        if not d:
            return None
        return build_view(enc, LIVE.output(eid), "live", d.get("model", ""))
    return build_view(enc, REFERENCE.output(eid), "reference", "reference")


def run_live(eids: list[str]) -> None:
    import anthropic

    from indication.generator import generate

    bar = st.progress(0.0, text="Calling Claude…")
    for n, eid in enumerate(eids, 1):
        try:
            out = generate(source.get(eid), model=model)
            LIVE.save(eid, out, model)
        except (anthropic.AuthenticationError, TypeError) as exc:
            # TypeError: the SDK found no credentials at all
            st.error(f"Could not authenticate with the Claude API: {exc}")
            break
        except Exception as exc:  # show it and continue with the rest
            st.error(f"{eid}: {exc}")
        bar.progress(n / len(eids), text=f"{n}/{len(eids)} done")
    bar.empty()


# ------------------------------------------------------------------ worklist
ids = source.list_ids()
encs = {i: source.get(i) for i in ids}
encs_sorted = sorted(ids, key=lambda i: encs[i].order.ordered_at)

rows = []
for eid in encs_sorted:
    enc = encs[eid]
    v = get_view(eid)
    rows.append({
        "Flags": " ".join(FLAG_ICON[f.kind] for f in v.flags if f.color != "gray") if v else "—",
        "Ordered": enc.order.ordered_at[11:16],
        "Pt": f"{'ED' if enc.setting == 'ED' else 'UC'} {enc.patient.age}{enc.patient.sex}",
        "Exam": enc.order.exam + (f" ({enc.order.laterality[0].upper()})" if enc.order.laterality else ""),
        "Order indication": enc.order.indication,
        "ID": eid,
    })

left, right = st.columns([6, 7], gap="medium")

with left:
    st.markdown("#### Worklist")
    if live:
        c1, c2 = st.columns(2)
        if c1.button("Generate all", width="stretch"):
            run_live(encs_sorted)
            st.rerun()
    sel = st.dataframe(
        rows,
        hide_index=True,
        width="stretch",
        height=min(38 * (len(rows) + 1), 760),
        on_select="rerun",
        selection_mode="single-row",
        column_config={"Flags": st.column_config.TextColumn(width="small"),
                       "Exam": st.column_config.TextColumn(width="large"),
                       "Order indication": st.column_config.TextColumn(width="medium")},
        key="worklist",
    )
    st.caption("🟠 differs from order · 🔴 side mismatch · 🟡 side missing · 🔵 side taken from note")

picked = sel.selection.rows if sel and sel.selection else []
eid = rows[picked[0]]["ID"] if picked else encs_sorted[0]
enc = encs[eid]

# ------------------------------------------------------------------ study pane
with right:
    o = enc.order
    st.markdown(
        f'<div class="hdr">{e(enc.setting)} · {e(eid)} · MRN {e(enc.patient.mrn)} · '
        f'{enc.patient.age} y {e(enc.patient.sex)} · ordered {e(o.ordered_at.replace("T", " "))}</div>'
        f'<div class="exam">{e(o.exam)}'
        + (f' — {e(o.laterality.upper())}' if o.laterality else "")
        + "</div>",
        unsafe_allow_html=True,
    )

    view = get_view(eid)
    if view is None:
        st.info("No live output for this study yet.")
        if st.button("Generate with Claude", type="primary"):
            run_live([eid])
            st.rerun()
        st.stop()

    origin = (f"Generated by {view.model}" if view.output_origin == "live"
              else "Demo mode: reference output written for testing, not a live model call")
    st.markdown(
        f'<div class="ind-box"><div class="ind-label">Clinical indication</div>'
        f'<div class="ind-text">{e(view.output.indication)}</div>'
        f'<div class="origin">{e(origin)}</div></div>',
        unsafe_allow_html=True,
    )

    chips = ""
    for f in view.flags:
        bg, fg = FLAG_STYLE[f.color]
        chips += f'<span class="chip" title="{e(f.detail)}" style="background:{bg};color:{fg};border-color:{fg}">{e(f.label)}</span>'
    st.markdown(
        (chips or '<span class="chip" style="background:#12301f;color:#5fd38d;border-color:#5fd38d">No flags</span>')
        + (f'<div class="ordered">Ordered as: <s>{e(o.indication)}</s>' if any(f.kind == "differs_from_order" for f in view.flags)
           else f'<div class="ordered">Ordered as: {e(o.indication)}')
        + "".join(f"<br>• {e(f.detail)}" for f in view.flags)
        + "</div>",
        unsafe_allow_html=True,
    )

    # fixed context panel: same 8 boxes, same positions, every exam
    cells = ""
    for item in view.context:
        none = len(item.lines) == 1 and item.lines[0].startswith(("Not documented", "None", "No relevant"))
        body = "".join(
            f'<div class="{"ctx-none" if none else "ctx-line"}">{e(line)}</div>' for line in item.lines
        )
        cells += f'<div class="ctx{" alert" if item.alert else ""}"><div class="ctx-label">{e(item.label)}</div>{body}</div>'
    st.markdown(f'<div class="ctx-grid">{cells}</div>', unsafe_allow_html=True)

    st.write("")
    t1, t2, t3, t4 = st.tabs(["Sources", "Scribe note", "Transcript", "Order / chart"])
    with t1:
        st.caption("Every fact in the sentence, with the exact text it came from. ✓ = quote found verbatim in the source.")
        for f in view.facts:
            mark = '<span class="ok">✓</span>' if f.verified else '<span class="bad">✗ not found</span>'
            st.markdown(
                f"{mark} **{e(f.role)}** — {e(f.fact)}  \n"
                f"<span style='color:#9aa4b5'>{e(f.source)}: “{e(f.quote)}”</span>",
                unsafe_allow_html=True,
            )
        st.markdown(f"**Evaluate for:** {e(', '.join(view.output.evaluate_for))}")
        st.markdown(f"**Order fit:** {e(view.output.order_indication_fit)} — {e(view.output.order_fit_explanation)}")
        st.markdown(f"**Documented side:** {e(view.output.documented_side)}")
        if live:
            if st.button("Regenerate"):
                run_live([eid])
                st.rerun()
    with t2:
        n = enc.scribe_note
        st.markdown(f"**Chief complaint:** {n.chief_complaint}\n\n**HPI:** {n.hpi}\n\n**Exam:** {n.exam}\n\n**Assessment/Plan:** {n.assessment_plan}")
    with t3:
        for turn in enc.transcript:
            st.markdown(f"**{turn.speaker}:** {turn.text}")
    with t4:
        st.json(enc.order.model_dump(), expanded=True)
        st.json(enc.chart.model_dump(), expanded=False)
