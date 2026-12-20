"""Turn an EHR patient into the same study view the worklist shows."""
from __future__ import annotations

import hashlib
import os
import threading

from indication.context import build_context
from indication.data_source import REFERENCE
from indication.exam import contrast_agent
from indication.pipeline import build_view
from indication.schema import Encounter, IndicationOutput

DEFAULT_MODEL = os.environ.get("INDICATION_MODEL", "claude-opus-5-5")
_cache: dict[str, tuple[IndicationOutput, str, str]] = {}
_lock = threading.Lock()


def _key(enc: Encounter) -> str:
    return hashlib.sha256(enc.model_dump_json().encode()).hexdigest()


def has_key() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


def get_output(enc: Encounter, mock_case: str = "", generate: bool = True) -> tuple[IndicationOutput | None, str, str]:
    """(output, origin, error). Live Claude output when a key is set; for the local
    mock cases without a key, the hand-written reference output."""
    k = _key(enc)
    if k in _cache:
        return _cache[k] + ("",)  # type: ignore[return-value]
    if generate and has_key() and enc.order.order_id != "none":
        try:
            from indication.generator import generate as gen
            out = gen(enc, model=DEFAULT_MODEL)
            with _lock:
                _cache[k] = (out, "live", DEFAULT_MODEL)
            return out, "live", ""
        except Exception as exc:  # show the error on the page, keep the context panel
            err = f"{type(exc).__name__}: {exc}"
            if not mock_case:
                return None, "", err
    else:
        err = "" if has_key() else "no_key"
    if mock_case and REFERENCE.output(mock_case) is not None:
        return REFERENCE.output(mock_case), "reference", err
    return None, "", err


def view_dict(enc: Encounter, info: dict, mock_case: str = "") -> dict:
    if info.get("order_source") != "ehr":  # reference outputs only fit the case's own order
        mock_case = ""
    out, origin, err = get_output(enc, mock_case)
    if out is not None:
        v = build_view(enc, out, origin, DEFAULT_MODEL if origin == "live" else "reference")
        view = v.model_dump(exclude={"encounter"})
    else:
        view = None
    return {
        "id": enc.encounter_id, "encounter": enc.model_dump(), "view": view, "error": err, "info": info,
        # the context panel needs no model, so it shows even when there's no sentence yet
        "context": [c.model_dump() for c in build_context(enc, out)] if view is None else None,
        "contrast": contrast_agent(enc.order),
    }
