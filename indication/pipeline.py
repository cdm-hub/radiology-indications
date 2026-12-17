"""Glue: encounter + model output -> everything the UI shows."""
from __future__ import annotations

from .context import build_context
from .exam import contrast_agent
from .flags import compute_flags, verify_facts
from .schema import Encounter, IndicationOutput, StudyView


def build_view(enc: Encounter, output: IndicationOutput, origin: str, model: str = "") -> StudyView:
    return StudyView(
        encounter=enc,
        output=output,
        facts=verify_facts(enc, output.facts),
        flags=compute_flags(enc, output),
        context=build_context(enc, output),
        contrast=contrast_agent(enc.order),
        output_origin=origin,
        model=model,
    )
