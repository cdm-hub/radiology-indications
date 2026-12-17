"""Data models.

Two halves:
  * Encounter  -- the INPUT: imaging order + ambient scribe note/transcript + chart.
                  Any data source (synthetic JSON today, Abridge / FHIR later) must
                  produce this shape. See data_source.py.
  * IndicationOutput -- what the language model returns (validated by structured output).
  * StudyView  -- what the UI shows: model output + deterministic flags + context panel.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

Side = Literal["left", "right", "bilateral"]


# --------------------------------------------------------------------------- input
class Patient(BaseModel):
    mrn: str
    age: int
    sex: Literal["F", "M", "X"]


class ImagingOrder(BaseModel):
    order_id: str
    exam: str  # e.g. "CT Head without contrast"
    modality: str  # CT, MR, US, XR
    laterality: Optional[Side] = None  # side on the order itself, if any
    indication: str  # the (often default) indication the order arrived with
    ordered_at: str
    ordering_provider: str


class ScribeNote(BaseModel):
    """Ambient-AI (Abridge-style) clinician note sections."""

    chief_complaint: str
    hpi: str
    exam: str
    assessment_plan: str


class TranscriptTurn(BaseModel):
    speaker: str  # "Clinician" / "Patient" / "Family" / "Nurse"
    text: str


class Medication(BaseModel):
    name: str
    sig: str = ""
    status: Literal["active", "held", "discontinued"] = "active"


class Allergy(BaseModel):
    substance: str
    reaction: str = ""
    severity: str = ""


class LabResult(BaseModel):
    name: str  # canonical names used by context.py: Creatinine, eGFR, WBC, Lactate, hCG, INR ...
    value: str
    unit: str = ""
    ref_range: str = ""
    flag: Literal["H", "L", "", "A"] = ""
    resulted_at: str = ""


class PriorImaging(BaseModel):
    id: str
    date: str
    exam: str
    impression: str


class Surgery(BaseModel):
    id: str
    procedure: str
    date: str = ""


class Chart(BaseModel):
    problem_list: list[str] = []
    medications: list[Medication] = []
    allergies: list[Allergy] = []
    labs: list[LabResult] = []
    prior_imaging: list[PriorImaging] = []
    surgical_history: list[Surgery] = []


class Encounter(BaseModel):
    encounter_id: str
    setting: Literal["ED", "Urgent Care"]
    arrived_at: str
    patient: Patient
    order: ImagingOrder
    scribe_note: ScribeNote
    transcript: list[TranscriptTurn] = []
    chart: Chart = Chart()


# --------------------------------------------------------------------------- model output
class SourcedFact(BaseModel):
    """One fact used in the indication, with the exact text it came from."""

    role: Literal["symptom", "side", "duration", "modifier", "history", "exam", "lab"] = Field(
        description="What part of the indication this fact supports."
    )
    fact: str = Field(description="The fact as phrased in the indication.")
    source: Literal["note", "transcript", "chart", "order"] = Field(
        description="Where the quote comes from."
    )
    quote: str = Field(
        description="Verbatim, contiguous excerpt (<=25 words) copied character-for-character from the source."
    )


class IndicationOutput(BaseModel):
    indication: str = Field(
        description="ONE sentence: symptom + side + duration + key modifier; evaluate for X."
    )
    problem_of_concern: str = Field(description="2-6 word name of the problem, e.g. 'acute confusion'.")
    evaluate_for: list[str] = Field(description="The 1-3 diagnoses the radiologist should look for.")
    facts: list[SourcedFact]
    lateralizing_complaint: bool = Field(
        description="True if the problem is one where the side matters for reading the exam."
    )
    documented_side: Literal["left", "right", "bilateral", "not_documented", "not_applicable"] = Field(
        description="Side of the complaint as documented in the note/transcript (NOT the order)."
    )
    order_indication_fit: Literal["matches", "nonspecific", "differs"] = Field(
        description=(
            "matches: the order's indication names the same problem; nonspecific: generic/default "
            "wording that is not wrong (e.g. 'pain'); differs: names a different problem (e.g. 'trauma' for AMS)."
        )
    )
    order_fit_explanation: str = Field(description="One short clause explaining order_indication_fit.")
    relevant_prior_imaging_ids: list[str] = Field(
        description="IDs from chart.prior_imaging that matter for this exam, most relevant first."
    )
    relevant_surgery_ids: list[str] = Field(
        description="IDs from chart.surgical_history that matter for this exam."
    )


# --------------------------------------------------------------------------- UI view
class Flag(BaseModel):
    kind: Literal["differs_from_order", "side_mismatch", "side_missing", "side_added", "order_nonspecific"]
    color: Literal["orange", "red", "yellow", "blue", "gray"]
    label: str
    detail: str


class Reading(BaseModel):
    """A lab value laid out for an instrument readout."""

    name: str
    value: str
    unit: str = ""
    flag: str = ""
    ref: str = ""


class ContextItem(BaseModel):
    label: str
    lines: list[str]  # "Not documented" when empty
    alert: bool = False  # highlight (e.g. on anticoagulant, eGFR < 45 before contrast, contrast allergy)
    empty: bool = False  # nothing on file / nothing relevant
    muted: bool = False  # present but does not affect this exam as ordered (e.g. eGFR for a non-contrast CT)
    note: str = ""  # short reason shown with a muted or alert box
    readings: list[Reading] = []


class VerifiedFact(SourcedFact):
    verified: bool  # quote found verbatim in the source text


class StudyView(BaseModel):
    encounter: Encounter
    output: IndicationOutput
    facts: list[VerifiedFact]
    flags: list[Flag]
    context: list[ContextItem]  # always the same 8 items, same order
    contrast: Optional[str] = None  # IV contrast agent of the exam as ordered: iodinated / gadolinium / None
    output_origin: Literal["live", "reference"]
    model: str = ""
