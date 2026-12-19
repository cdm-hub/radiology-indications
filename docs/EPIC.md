# Trying it with Epic

There are three ways in, from quickest to most real. All three use the same code path:
SMART on FHIR sign-in, FHIR reads, then the same sentence, flags and 8-box panel as the worklist.

## 1. Local FHIR server (works right now, no Epic account)

The cockpit serves the 20 synthetic cases as a FHIR R4 server at `/mock-fhir`, with a fake
SMART sign-in that approves instantly. Start the cockpit, then open:

- <http://localhost:8765/launch?iss=http://localhost:8765/mock-fhir&launch=ED-003>: an EHR launch for ED-003 (side mismatch)
- <http://localhost:8765/launch?iss=http://localhost:8765/mock-fhir>: a standalone launch with a patient picker

This is exactly what happens after Epic hands the app a patient, so if it works here, the only
new thing in Epic is the sign-in.

## 2. Epic's public sandbox (fhir.epic.com)

**Register the app (once, about 5 minutes, free):**

1. Create an account at <https://fhir.epic.com> and open **Build Apps**, then **Create**.
2. Fill in:
   - **Application audience:** Clinicians or Administrative Users
   - **Incoming APIs:** pick the R4 *Read* and *Search* entries for Patient, Encounter, ServiceRequest, DocumentReference (Clinical Notes), Binary (Clinical Notes), Condition (Problems), MedicationRequest, AllergyIntolerance, Observation (Labs), DiagnosticReport (Results), Procedure
   - **Redirect URI:** `http://localhost:8765/callback`. If the form only accepts https, use `https://localhost:8765/callback` and start the cockpit with `--https` (see below).
   - **Confidential client:** No (the app is a public client and uses PKCE)
   - **SMART on FHIR version:** R4. **SMART scope version:** SMART v1
3. Accept the terms, click **Save & Ready for Sandbox**, then copy the **Non-Production Client ID**.
   Epic says changes can take up to an hour to reach the sandbox; some people report up to a day.

**Configure:** add to `.env`:

```
EPIC_CLIENT_ID=<your non-production client ID>
FHIR_ISS=https://fhir.epic.com/interconnect-fhir-oauth/api/FHIR/R4
ANTHROPIC_API_KEY=<your key>     # needed to write sentences for real patients
```

**EHR launch (closest to real use):** in fhir.epic.com go to **Documentation > Launching** (the sandbox
launcher). Choose your app and a test patient, enter `http://localhost:8765/launch` as the launch URL,
and click **Launch**. Epic adds `iss` and `launch` to the URL, our app sends you to Epic's sign-in, and
you land on the patient.

**Standalone launch:** open <http://localhost:8765/launch>. Sign in with Epic's sandbox clinician
login (`FHIR` / `EpicFhir11!`, as published in Epic's sandbox documentation), then pick Camila Lopez or Derrick Lin, or paste any sandbox
patient FHIR ID.

**What to expect:** sandbox patients have labs, meds, allergies and problems, but few or no notes and
usually no imaging order. When no imaging order is on file, the page shows a small **Test order**
row: type the exam and the order's reason (e.g. `CT Head without contrast`, `Head trauma`) and the
app writes the indication from that patient's chart. With no clinician note the sentence will be thin.
That is the sandbox's limit, not the app's.

**HTTPS:** `.venv/bin/python -m cockpit.server --https` serves <https://localhost:8765> with a
self-signed certificate (your browser will warn once; choose to proceed).

## 3. CDS Hooks (order-time suggestion)

The cockpit is also a CDS Hooks service: `GET /cds-services` (discovery) and
`POST /cds-services/radiology-indication` (`order-sign`). When an imaging order is signed it returns
one card: the sentence (or the side/problem warning first), a **Use this indication** suggestion that
replaces the order's reason for exam, and a link to the full view.

Try it at <https://sandbox.cds-hooks.org>: add the service `http://localhost:8765/cds-services`. The
sandbox calls from your browser, so localhost works. Its demo patients live on a public FHIR server,
so the card needs an API key. Epic's public sandbox can't run CDS Hooks. In a real Epic build, the
hook is set up by the site's Epic team (a BPA backed by an external CDS service). Not yet confirmed:
whether Epic applies an `update` suggestion to an imaging order's reason for exam.

## How the FHIR data is mapped

| Epic resource | Becomes |
|---|---|
| Patient | age, sex, MRN |
| ServiceRequest (imaging) | the order: exam, side (bodySite or exam name), reason for exam |
| DocumentReference + Binary (`clinical-note`) | latest clinician note, split into CC / HPI / Exam / A&P by its headings; a note typed "transcript" fills the transcript |
| Condition (`problem-list-item`) | problem list |
| MedicationRequest (`active`) | medications |
| AllergyIntolerance | allergies |
| Observation (`laboratory`) | labs, named by LOINC (Cr, eGFR, WBC, lactate, hCG, INR, …) |
| DiagnosticReport (imaging) | prior imaging, impression from `conclusion` or the report text |
| Procedure | surgical history |

Code: `ehr/smart.py` (sign-in), `ehr/fhir_source.py` (mapping), `ehr/mock_fhir.py` (local server),
`ehr/cds_hooks.py`, tests in `tests/test_ehr.py` (every synthetic case round-trips Encounter → FHIR → Encounter).

Nothing here stores PHI on disk except `data/feedback.jsonl` (your Y/N ratings with the sentence),
which git ignores. Use only the sandbox or synthetic data until there is a BAA and a security review.
