# Living room — P1: five-capture review

## Capture

User authorized this living-room batch following the office capture. Five separate captures completed at `data/location-survey/captures/living-room/P1/as-is/run-001/` through `run-005/`, each with 816,128 frames at 48 kHz. Locked settings: 10-second low-to-high sweep, 50% output, two-second pre-window, five-second post-window, three-second gaps.

All five are finalized, without clipping/callback flags or detected OS volume/gain changes. Living-room/P1 labels, note snapshots, and source hashes match. Output 25% → 50% → 25%, unmuted, restored and verified; input stayed 50%. Individual offline impulse recovery completed for all five, with source/output hashes rechecked. No REW, additional playback, or listening playback was used.

Surface and exact placement/orientation are not documented. P1 is a digital position identifier, not proof of a physical marker or reproducible restoration.

## Quality observations

Inspected raw 20 ms power envelopes and candidate-aligned causal octave-band envelopes, including recovered tails through 4.7 seconds. All recordings are retained separately; no averaging, trimming, or formal exclusion.

- The first three recordings have whole-recording RMS near −43 dBFS; runs 004/005 are lower at −43.65/−44.04 dBFS. Across all five, the spread is about 1.07 dB. OS settings stayed fixed, but this does not establish the cause or exclude hardware processing/geometry changes.
- Main early-decay shapes agree reasonably, including runs 004/005. In the descriptive 40–350 ms comparison window, median per-bin ranges across all five are 1.50/1.15/1.45/1.08 dB at 500/1000/2000/4000 Hz; maximum ranges are 3.43/2.45/3.06/2.27 dB. These are not validated acceptance criteria.
- Run 005 has a clear repeat-specific late high-frequency energy rise. At 4 kHz it rises after roughly one second and remains elevated through the end of the inspected response; at 2 kHz a smaller rise appears after about three seconds. It differs from runs 001–004, whose high-frequency tails are relatively steady. This is not a statistical high/low rejection; it is a waveform-based review flag. Its cause is not established.
- Conservative peak-bin-to-tail contrast at 4 kHz is 46.4 dB for run 005 versus 61.5–63.1 dB for the first four. Its half-second late-window power range is 4.8 dB at 4 kHz and 3.9 dB at 2 kHz. These diagnostics are not calibrated acoustic SNR.
- Main band decays approach background in roughly 0.5–1.0 seconds; no obvious truncation of the main decay by the five-second post-window. Run 005's later rise must not be interpreted as a long room tail without review.
- The unchanged exploratory decay screen flags noise-biased integration/endpoint sensitivity at 500–1000 Hz and curved early fits throughout. Run 005 additionally has stronger 4 kHz integrated-tail sensitivity. No T20 or room ranking is accepted.

## Decision

Keep the batch; acquisition succeeded and the first four provide reasonably consistent exploratory responses. Retain run 005 with a high-frequency late-tail review flag, withholding its high-frequency quantitative interpretation pending investigation. Ask whether anything moved or made noise during the final sweep, and whether placement changed during the last two captures. Do not silently exclude it or average it into a room estimate. No automatic rerun is scheduled; a replacement, if needed, requires user approval. Even the first four are not yet validated acoustic measurements.

## Evidence

Parent `capture.json`, `capture.log`, `plan.json`, `verification.json`, and original note source; `analyses.json`; individual screening logs and `screens.json`; `review_waveforms.py`, `waveforms.json`, `waveforms.png`; `integrity.json`.
