"""Run Claude on every synthetic encounter and compare with the reference outputs.

    python scripts/run_all.py              # all encounters
    python scripts/run_all.py ED-001 ED-009

Saves live outputs to data/live_outputs/ (the app's Live mode reads them) and
prints a side-by-side check of the flags and documented side.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

load_dotenv()

from indication.data_source import LIVE, REFERENCE, JsonFolderSource
from indication.generator import DEFAULT_MODEL, generate
from indication.pipeline import build_view


def flagset(v):
    return sorted(f.kind for f in v.flags if f.kind != "order_nonspecific")


def main(ids):
    src = JsonFolderSource()
    ids = ids or src.list_ids()
    agree = 0
    for eid in ids:
        enc = src.get(eid)
        out = generate(enc)
        LIVE.save(eid, out, DEFAULT_MODEL)
        live = build_view(enc, out, "live")
        ref = build_view(enc, REFERENCE.output(eid), "reference")
        same = flagset(live) == flagset(ref) and out.documented_side == ref.output.documented_side
        agree += same
        unverified = [f.quote for f in live.facts if not f.verified]
        print(f"\n{'OK  ' if same else 'DIFF'} {eid}  {enc.order.exam}")
        print(f"  live: {out.indication}")
        print(f"  ref : {ref.output.indication}")
        print(f"  flags live={flagset(live)} ref={flagset(ref)}  side live={out.documented_side} ref={ref.output.documented_side}")
        if unverified:
            print(f"  quotes not found in source: {unverified}")
    print(f"\nFlags and side agree with reference on {agree}/{len(ids)} encounters.")


if __name__ == "__main__":
    main(sys.argv[1:])
