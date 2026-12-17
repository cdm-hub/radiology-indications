<!-- claude-projects-attribution: {"github_login":"guinnessmacmillan-glitch"} -->
_Requested by **Cody** · [project thread](https://claude.ai/code/project/chan_01Um3JF13k5xUqVTEvWkQfM2?thread=cmsg_01Um3JF13k5xUqVTEvWkQfM2BK7w4tbtTUaaruJ2Fm7PbF)_

## Cockpit view for tailored indications

Replaces the Streamlit screen with a local single-page dashboard (`cockpit/`, standard-library Python server, no new dependencies). It includes the proof-of-concept commit from PR 1, so PR 1 can be closed once this merges.

- Four warning lights in fixed slots (differs from order, side mismatch, side missing, side from note), dark unless they apply, plus ORDER / NOTE side letters.
- The indication sentence is larger, with the "evaluate for" target in bold and the documented side underlined.
- The 8 context boxes stay fixed: top row is what you read with (priors, surgery, cancer, WBC/lactate), bottom row is protocol and safety (anticoag, Cr/eGFR, pregnancy, contrast allergy).
- Amber only marks protocol and safety cautions, and contrast and pregnancy rules take the exam into account (`indication/exam.py`, `indication/context.py`).
- The worklist shows the real problem instead of the order's default text. Keyboard: ↑↓, 1-4 tabs, L live/demo, G generate.
- Double-click `Start Cockpit.command` to run it. Design versions v1–v4 are kept for comparison, and screenshots are in `docs/iterations/`.

Tests: `python -m pytest` (47 pass).

🤖 Generated with [Claude Code](https://claude.com/claude-code)
