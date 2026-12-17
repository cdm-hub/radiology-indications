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

![Worklist view](docs/screenshot.png)

All patients are **synthetic**. No real PHI is in this repository.

---

## Cockpit view (recommended)

Double-click **`Start Cockpit.command`** in Finder (the first run sets itself up). It opens <http://localhost:8765> in your browser. Or from Terminal: `.venv/bin/python -m cockpit.server`.

- **↑ / ↓** (or j / k) move through the worklist. **1 2 3 4** switch Sources, Note, Transcript, All priors. **L** toggles Demo/Live; **G** generates the current study in Live mode.
- Four warning lights sit in fixed slots and stay dark unless they apply. ORDER and NOTE show the side as a letter.
- The 8 context boxes never move. Top row: what you read with (priors, surgery, cancer, WBC/lactate). Bottom row: protocol and safety (anticoag, Cr/eGFR, pregnancy, contrast allergy).
- **Amber = could change the protocol or safety**: anticoagulation, eGFR below 45 (iodinated) or 30 (gadolinium) when IV contrast is ordered, a contrast allergy matching the agent ordered, and pregnancy unknown or positive before CT, non-extremity radiographs or gadolinium. Items that don't affect the exam as ordered are dimmed with the reason.
- Earlier design versions are kept at `/v1.html` to `/v4.html` for comparison; screenshots are in `docs/iterations/`.

The Streamlit app below still works.

## Run it on a Mac (no coding needed)

You need Python 3.10 or newer. Check with `python3 --version` in Terminal. If it's missing, install it from <https://www.python.org/downloads/> or with `brew install python`.

```bash
# 1. Get the code (or download the ZIP from GitHub and unzip it)
git clone https://github.com/cdm-hub/radiology-indications.git
cd radiology-indications

# 2. One-time setup
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 3. Start the app (opens in your browser)
streamlit run app.py
```

The app opens in **Demo mode**. Demo mode shows reference outputs for all 20 cases and needs no API key. Click a row in the worklist to open that study.

Next time, just run `cd radiology-indications && source .venv/bin/activate && streamlit run app.py`.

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

Then, in the app, expand the sidebar (`>>` at top left), choose **Live (Claude)**, and click **Generate all**, or open a study and click **Generate with Claude**. Live results are saved in `data/live_outputs/` (also not committed).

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
                                                         Streamlit worklist view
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
| `app.py` | The worklist UI |
| `scripts/run_all.py` | Run Claude on all cases and compare with the reference outputs |
| `tests/` | `python -m pytest` |

### Plugging in real data later

Write a class with `list_ids()` and `get(id) -> Encounter` (see `indication/data_source.py`) that maps the Abridge note and transcript plus FHIR `ServiceRequest`, `Condition`, `MedicationRequest`, `AllergyIntolerance`, `Observation`, `DiagnosticReport` and `Procedure` into the `Encounter` format. Nothing else needs to change.

### Out of scope for this version

Protocol/appropriateness checking, Epic integration, and formal accuracy metrics.
