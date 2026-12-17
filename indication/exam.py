"""Plain rules about the ordered exam itself (no model involved)."""
from __future__ import annotations

import re
from typing import Literal, Optional

from .schema import ImagingOrder

Agent = Literal["iodinated", "gadolinium"]

IODINATED_TERMS = ["iodinated", "iodine", "iohexol", "omnipaque", "iopamidol", "isovue", "visipaque"]
GADOLINIUM_TERMS = ["gadolinium", "gadobutrol", "gadavist", "gadoterate", "dotarem", "multihance"]


def contrast_agent(order: ImagingOrder) -> Optional[Agent]:
    """Which IV contrast agent the exam as ordered will use, if any."""
    ex = order.exam.lower()
    mod = order.modality.upper()
    uses = bool(re.search(r"\bwith (iv )?contrast\b", ex) or re.search(r"\bwith and without\b", ex)
                or re.search(r"\b(cta|mra|ctv|mrv)\b", ex))
    if not uses:
        return None
    if mod == "CT" or ex.startswith("ct"):
        return "iodinated"
    if mod in ("MR", "MRI") or ex.startswith("mr"):
        return "gadolinium"
    return None


def allergy_agent(substance: str) -> Optional[Agent]:
    s = substance.lower()
    if any(t in s for t in GADOLINIUM_TERMS):
        return "gadolinium"
    if any(t in s for t in IODINATED_TERMS) or "contrast" in s:
        return "iodinated"
    return None


EXTREMITY = ["hand", "finger", "thumb", "wrist", "forearm", "elbow", "humerus", "shoulder", "clavicle",
             "knee", "tibia", "fibula", "ankle", "foot", "toe", "calcaneus"]


def ionizing_to_pelvis(order: ImagingOrder) -> bool:
    """True when pregnancy status should gate the exam: CT, or radiographs not limited to an extremity.

    Ultrasound and MRI use no ionizing radiation; extremity radiographs give negligible uterine dose.
    """
    mod, ex = order.modality.upper(), order.exam.lower()
    if mod == "CT" or ex.startswith("ct"):
        return True
    if mod in ("XR", "CR", "DX", "FL", "NM") or ex.startswith("xr"):
        return not any(re.search(r"\b" + t, ex) for t in EXTREMITY)
    return False
