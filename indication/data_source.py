"""Where encounters come from.

Everything downstream only sees `Encounter` objects. To plug in real data
(Abridge note export, Epic FHIR DiagnosticReport/ServiceRequest/Observation...),
write another class with the same two methods and pass it to the app.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional, Protocol

from .schema import Encounter, IndicationOutput

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


class EncounterSource(Protocol):
    def list_ids(self) -> list[str]: ...

    def get(self, encounter_id: str) -> Encounter: ...


class JsonFolderSource:
    """Synthetic encounters stored as one JSON file per encounter."""

    def __init__(self, folder: Path = DATA / "encounters"):
        self.folder = Path(folder)

    def list_ids(self) -> list[str]:
        return sorted(p.stem for p in self.folder.glob("*.json"))

    def get(self, encounter_id: str) -> Encounter:
        return Encounter.model_validate_json((self.folder / f"{encounter_id}.json").read_text())


# A future FhirSource / AbridgeSource would map:
#   ServiceRequest (code, bodySite laterality, reasonCode)      -> ImagingOrder
#   Abridge note sections / DocumentReference                   -> ScribeNote
#   Abridge transcript                                          -> TranscriptTurn[]
#   Condition, MedicationRequest, AllergyIntolerance,
#   Observation (labs), DiagnosticReport (prior impressions),
#   Procedure (surgical history)                                -> Chart


class OutputStore:
    """Saved model outputs: hand-written reference outputs and cached live outputs."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)

    def get(self, encounter_id: str) -> Optional[dict]:
        p = self.folder / f"{encounter_id}.json"
        if not p.exists():
            return None
        return json.loads(p.read_text())

    def output(self, encounter_id: str) -> Optional[IndicationOutput]:
        d = self.get(encounter_id)
        return IndicationOutput.model_validate(d["output"]) if d else None

    def save(self, encounter_id: str, output: IndicationOutput, model: str) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / f"{encounter_id}.json").write_text(
            json.dumps({"model": model, "output": output.model_dump()}, indent=2)
        )


REFERENCE = OutputStore(DATA / "reference_outputs")
LIVE = OutputStore(DATA / "live_outputs")
