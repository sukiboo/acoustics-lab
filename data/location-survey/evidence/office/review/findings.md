# Office — P1: five-capture review

## Capture and provenance

User explicitly requested the office batch. Five independent captures completed at `data/location-survey/captures/office/P1/as-is/run-001/` through `run-005/`. Each uses the locked 10-second low-to-high sweep at 50% output, two-second pre-window, five-second post-window, and three-second inter-capture gaps. No REW commands were used.

Every capture has 816,128 frames at 48 kHz, no clipping/callback flags, finalized files, matching office/P1 metadata and note snapshots, and verified source hashes. Output was restored from 50% to the original 25%, unmuted, with verification; input gain stayed 50%.

Office P1 is a digital position label only. The surface and exact position/orientation have not been supplied. The kitchen-table description does not apply here.

## Offline recording-quality review

All five individual impulse recoveries completed. Source and recovery-output hashes still match. Inspected raw power-envelope overlays and causal octave-band response envelopes through the extended tail, without listening playback. Retained every capture with no averaging, trimming, or formal exclusions.

- Main response/early-decay envelopes agree reasonably across the five captures. In the descriptive 40–350 ms window, median per-bin ranges across repeats are 1.07/1.04/1.06/0.87 dB at 500/1000/2000/4000 Hz; maximum per-bin ranges are 2.62/2.05/2.43/2.54 dB. These are diagnostics, not acceptance criteria or accuracy claims.
- Raw whole-recording RMS spans about 0.56 dB; run 001 is lower than the later repeats. Do not treat that as contamination without independent evidence.
- Review flag: run 004 has repeat-specific late 4 kHz energy rises around 1.1–2.6 seconds after the candidate, unlike its main early-decay shape. This is observed energy, not a confirmed noise source. Retain and flag its late tail for noise-estimation/decay review; do not automatically delete the run or call it a high/low statistical outlier.
- Run 003 also has intermittent raw late-background rises, without an obvious major mismatch in the main recovered decay.
- The main band decays approach background within roughly 0.6–1.0 seconds. Five-second post-sweep recording does not appear to truncate the visible tail.
- The unchanged exploratory screen flags background-biased integration at 500–1000 Hz and poor/curved early fits. At 2–4 kHz it also flags curvature. These common limitations remain unresolved; no validated T20 or office-versus-kitchen ranking is available.

## Recommendation

Keep this batch. No whole-batch rerun is indicated by the acquisition checks and waveform inspection. Retain run 004's late-tail review flag and all five originals. This supports continuing an exploratory location survey, not declaring the room measurements acoustically validated. A replacement or return capture may be warranted if later noise-aware validation identifies an unusable fit. No further playback is scheduled.

## Evidence

Parent `capture.json`, `capture.log`, `plan.json`, `verification.json`, and note source; `analyses.json`; five per-run screen logs and `screens.json`; `review_waveforms.py`, `waveforms.json`, `waveforms.png`; `integrity.json`.
