"""Calls Claude to write the indication sentence and pick relevant chart items.

Only the judgment calls go to the model (what the problem is, the sentence,
side as documented, whether the order's indication fits, which priors matter).
Flags, quote checking, and the lab/med/allergy panel are computed in plain
Python (flags.py, context.py) so they are predictable and auditable.
"""
from __future__ import annotations

import json
import os

import anthropic

from .schema import Encounter, IndicationOutput

DEFAULT_MODEL = os.environ.get("INDICATION_MODEL", "claude-opus-5-5")

SYSTEM_PROMPT = """\
You write the clinical indication that a radiologist reads before opening an emergency \
department or urgent care imaging study. The order usually arrives with a default or vague \
indication ("trauma", "pain"). Your job is to replace it with the single most useful \
sentence for setting the radiologist's pretest probability, using the ambient-scribe \
note, the visit transcript and the chart.

THE SENTENCE
- Exactly one sentence, ideally 20-35 words, no line breaks.
- Pattern: <symptom/problem> + <side, if any> + <duration or time of onset> + <the 1-3 \
modifiers that most change the differential> ; evaluate for <the 1-2 target diagnoses>.
  Example: "Left flank pain radiating to the groin x6h with gross hematuria and vomiting; \
evaluate for obstructing left ureteral stone."
- Modifiers worth including, when documented: anticoagulation for head imaging, active or \
prior cancer, prior episode of the same disease, key vital sign or lab (fever, WBC, D-dimer, \
hCG), key exam finding, mechanism of injury, last-known-well time for stroke, relevant \
surgery (e.g. prior bowel surgery for obstruction). Leave out anything that does not change \
what the radiologist looks for.
- Use standard radiology shorthand (x6h, x3 days, s/p, LKW, NIHSS) and numbers with units.
- "Evaluate for" names what the referring clinician is worried about, phrased as findings \
a radiologist can confirm or exclude. Do not hedge with long differentials.

GROUND RULES
- Use only what is documented. Never invent a side, a duration, a value or a history. If \
the side of a lateralizing complaint is not documented, write "(side not documented)" in \
its place.
- Prefer the clinician's note; use the transcript to fill gaps (e.g. which side the patient \
pointed to, when it started). If they conflict, follow the note.
- The order's own indication and laterality are NOT evidence of the patient's problem. \
They are what you are checking.
- Side: documented_side is the side of the complaint from the note/transcript. For \
neurologic deficits, it is the side of the symptoms (left arm weakness = "left"). Use \
"not_applicable" for midline or non-lateral problems (e.g. confusion, diffuse abdominal \
pain, cough with bilateral findings). Set lateralizing_complaint true whenever knowing the \
side would change where the radiologist looks (flank, limb, ovary, testis, focal chest or \
abdominal quadrant pain, focal neuro deficit).
- order_indication_fit: "matches" if the order's indication names the same problem; \
"nonspecific" if it is generic but not wrong ("abdominal pain" for renal colic); "differs" \
if it points to a different problem or protocol ("head trauma" for confusion without a \
fall, "PE" for suspected dissection).

SOURCES
- For every fact in the sentence, add an entry to facts with a quote copied \
character-for-character from the note, transcript, chart or order (a contiguous excerpt \
of at most 25 words; do not paraphrase, fix spelling, or join separate sentences). These \
quotes are checked automatically.

CHART ITEMS
- relevant_prior_imaging_ids: IDs of prior studies a radiologist would want to compare \
with or that change interpretation for THIS exam. Most relevant first. Empty list if none.
- relevant_surgery_ids: IDs of operations that change interpretation of THIS exam.
"""


def build_user_message(enc: Encounter) -> str:
    """Render the encounter as labeled sections. IDs are kept so the model can cite them."""
    payload = enc.model_dump()
    return (
        "Write the indication for this imaging order.\n\n"
        f"<encounter>\n{json.dumps(payload, indent=1)}\n</encounter>"
    )


class GenerationError(RuntimeError):
    pass


def generate(enc: Encounter, model: str = DEFAULT_MODEL, client: anthropic.Anthropic | None = None) -> IndicationOutput:
    client = client or anthropic.Anthropic()
    kwargs = dict(
        model=model,
        max_tokens=16000,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": build_user_message(enc)}],
        output_format=IndicationOutput,
        output_config={"effort": "medium"},
    )
    try:
        # Server-side fallback: if the request is declined by a safety classifier,
        # the API retries on a fallback model inside the same call.
        response = client.beta.messages.parse(
            betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs
        )
    except anthropic.BadRequestError:
        # Fallbacks not available for this model/account: plain request.
        response = client.messages.parse(**kwargs)

    if response.stop_reason == "refusal":
        raise GenerationError("The model declined this request.")
    if response.stop_reason == "max_tokens":
        raise GenerationError("The response was cut off (max_tokens).")
    parsed = response.parsed_output
    if parsed is None:
        raise GenerationError("The response did not match the expected format.")
    return parsed
