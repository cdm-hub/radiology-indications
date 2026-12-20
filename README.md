# Tailored Clinical Indications for Radiology Orders (proof of concept)

ED and urgent care imaging orders often arrive with a default indication ("Head trauma", "Abdominal pain") that doesn't say what the clinician is actually worried about. This tool reads the **ambient-scribe note** (Abridge-style), the **visit transcript**, and the **chart**. It then writes **one sentence** for the radiologist:

> *Right flank pain radiating to the right groin x5h with gross hematuria and vomiting, prior left ureteral stone (2021); evaluate for obstructing right ureteral stone and hydronephrosis.*

Next to the sentence it shows:

- **Color-coded flags**
  - 🟠 **Differs from order**: the note's problem is not what the order says (e.g. "head trauma" for delirium with no fall).
  - 🔴 **Side mismatch**: the order says LEFT, the note says RIGHT.
  - 🟡 **Side missing**: a lateralizing complaint with no side anywhere.
  - 🔵 **Side from note**: the order had no side, so the side in the sentence came from the note or transcript.
  - Gray "Order indication nonspecific" (e.g. "pain") is informational only.
- **Context panel**: the same 8 boxes in the same place for every exam. They are prior relevant imaging (with impressions), anticoagulants/antiplatelets, creatinine/eGFR, WBC/lactate, pregnancy status, cancer history, relevant surgeries, and contrast allergy. A box with nothing in it says so. Abnormal or important values are highlighted.
- **Sources tab**: each fact in the sentence with the exact quote it came from. Each quote is **automatically checked** against the note, transcript, and chart. ✓ means it was found word for word, ✗ means it wasn't.

![Indication view](docs/screenshot.png)

All patients are **synthetic**. No real PHI is in this repository.

---

## Run it

Double-click **`Start Cockpit.command`** in Finder (the first run sets itself up). It opens <http://localhost:8765>. Or from Terminal: `.venv/bin/python -m cockpit.server`.

First-time setup by hand, if you prefer (Python 3.10+):

```bash
git clone https://github.com/cdm-hub/radiology-indications.git
cd radiology-indications
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m cockpit.server
```

**The page.** One sentence, big. A flag appears above it only when something is wrong (side mismatch, differs from order, side missing, side from note). Click any phrase in the sentence to see the exact quote it came from (← → step through them). Below it, the same 8 slots for every exam: priors, surgery, cancer, WBC/lactate on top; anticoag, Cr/eGFR, pregnancy, contrast allergy below. Amber means it could change the protocol or safety. Press **space** for the note, transcript and priors, with the quoted text highlighted. **Y / N** records whether the sentence was accurate (saved to `data/feedback.jsonl`). **↑ / ↓** move through the worklist; click DEMO to switch to Live.

## Try it with Epic

See **[docs/EPIC.md](docs/EPIC.md)**: a local FHIR server with the 20 cases (works now), Epic's public sandbox (needs a free fhir.epic.com app registration), and a CDS Hooks service that suggests the indication when the order is signed.

### Live mode (Claude writes the indications)

Live mode calls Claude (default model `claude-opus-5-5`). It needs a Claude API account from the Claude Console. This is separate from a claude.ai subscription and is billed per use (roughly a few cents per case). Set it up one of two ways:

**Option A: browser sign-in (no key to manage)**

```bash
brew install anthropics/tap/ant
ant auth login        # approve in the browser tab that opens
```

**Option B: API key.** Create a key at <https://platform.claude.com/keys/api-keys>, then:

```bash
cp .env.example .env
open -e .env          # paste your key after ANTHROPIC_API_KEY=, then save
```

`.env` is listed in `.gitignore`, so your key is never committed.

Then click **DEMO** at the top of the worklist to switch to **LIVE**, open a study and click **Write indication**. Live results are saved in `data/live_outputs/` (also not committed).

To run every case from Terminal and compare Claude's flags and side with the reference outputs:

```bash
python scripts/run_all.py              # all 20
python scripts/run_all.py ED-001       # one case
```

---

## The 20 synthetic cases

| ID | Exam | Order says | What the case tests |
|---|---|---|---|
| ED-001 | CT head | Head trauma | **AMS/delirium (UTI) with no fall**, on apixaban → 🟠 differs |
| ED-002 | CT A/P stone | Abdominal pain | Renal colic, **side only in the note** (right) → 🔵 |
| ED-003 | US LE venous (L) | Leg swelling | **Order LEFT, note RIGHT** DVT → 🔴 |
| ED-004 | US appendix | Abdominal pain | Appendicitis, 19F, hCG negative |
| ED-005 | CTA chest PE | Shortness of breath | PE: OCP + recent knee arthroscopy |
| ED-006 | CTA head/neck | Code stroke | Order already matches (left deficits, LKW, NIHSS) |
| ED-007 | CT A/P w/ contrast | Abd pain, N/V | SBO, prior hemicolectomy for colon cancer, **eGFR 37** |
| UC-008 | XR wrist (L) | Trauma | FOOSH, snuffbox tenderness |
| ED-009 | CT A/P stone | Flank pain | Renal colic, **no side documented anywhere** → 🟡 |
| ED-010 | CT head | Head trauma | **Control**: real fall on warfarin, should have no flags |
| ED-011 | US RUQ | Suspected cholecystitis | Order already matches |
| ED-012 | CTA chest PE | PE suspected | **Aortic dissection** concern → 🟠 (wrong protocol) |
| ED-013 | US pelvis | Pelvic pain | Left ovarian torsion, known cyst |
| ED-014 | MRI L-spine | Low back pain | Cauda equina, lung cancer history, **gadolinium allergy** |
| UC-015 | XR chest | Cough | RLL pneumonia, COPD |
| UC-016 | XR knee (R) | Knee pain | **Order RIGHT, injury LEFT** → 🔴 |
| ED-017 | US scrotum | Scrotal pain | Right testicular torsion, 15M |
| ED-018 | CT A/P w/ contrast | Abdominal pain | Diverticulitis, **iodinated contrast allergy** |
| ED-019 | US OB <14 wk | Pregnancy, 1st trimester | **Ectopic** concern → 🟠, hCG 3,200 |
| ED-020 | CT head | Headache | Thunderclap headache → SAH |

Each case is one file in `data/encounters/`. Printable PDF versions of six cases are in `data/pdfs/` (re-make them with `python scripts/make_pdfs.py`). The hand-written reference output for each case is in `data/reference_outputs/`.

> The reference outputs were written by Claude while building this proof of concept. They serve as the demo content and as the expected answers for testing. They are **not** live model output, and the app labels them that way.

---

## How it works

```
data source ──► Encounter ──► Claude (structured output) ──► IndicationOutput
 (JSON today;                    • the sentence                    │
  Abridge/FHIR later)            • problem, "evaluate for"         ▼
                                 • documented side      rules (no AI): flags, quote check,
                                 • order fit                        context panel
                                 • relevant prior/surgery IDs       │
                                                                    ▼
                                                         cockpit page / Epic (SMART) / CDS Hooks card
```

Claude only makes the **judgment calls**: what the problem is, how to phrase the sentence, which side the note documents, whether the order's indication fits, and which priors and surgeries matter. Everything else is plain Python rules, so it's predictable and auditable:

- **Flags** are computed from the model's documented side vs. the order's laterality.
- **Quotes** are checked word for word against the source text.
- **Labs, meds, allergies, pregnancy, and cancer history** are read straight from the chart. A number in the panel is always a number from the chart.
- **Priors and surgeries** can only be picked by ID from the chart's own lists, so the model can't make up a prior study.

| File | What it does |
|---|---|
| `indication/schema.py` | Input (`Encounter`) and output (`IndicationOutput`) formats |
| `indication/generator.py` | The prompt and the Claude call |
| `indication/flags.py` | Flags and quote verification |
| `indication/context.py` | The fixed 8-box context panel |
| `indication/data_source.py` | Loads encounters; swap this for real data |
| `cockpit/` | The page and its local server |
| `ehr/` | Epic: SMART sign-in, FHIR mapping, local FHIR server, CDS Hooks |
| `scripts/run_all.py` | Run Claude on all cases and compare with the reference outputs |
| `tests/` | `python -m pytest` |

### Real data

FHIR is done: `ehr/fhir_source.py` reads any FHIR R4 server (Epic included) into the `Encounter` format. In Epic, an Abridge note is filed as a clinical note, so it arrives through DocumentReference like any other note. The raw Abridge transcript is not in Epic; if Abridge's API can supply it, file it as a note typed "transcript" or add a source next to `ehr/fhir_source.py`.

### Out of scope for this version

Protocol/appropriateness checking, production Epic deployment, and formal accuracy metrics.
