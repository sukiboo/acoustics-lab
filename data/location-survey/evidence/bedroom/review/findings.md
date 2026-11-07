# Bedroom — P1: five-capture review

## Capture

Five explicitly authorized, separate low-to-high captures completed at `data/location-survey/captures/bedroom/P1/as-is/run-001/` through `run-005/`, each with 816,128 frames at 48 kHz. Locked settings: 10-second sweep at 50% output, two-second pre-window, five-second post-window, three-second gaps. Surface and exact placement/orientation remain undocumented; P1 is a digital identifier, not a physical marker.

All five finalized without clipping/callback flags or detected OS volume/gain changes. Bedroom/P1 labels, note snapshots, source hashes, and subsequent recovery-output hashes match. Original output 25% → 50% → 25%, unmuted, restored/verified; input stayed 50%. Five individual offline impulse recoveries completed. No REW or extra playback was used.

## Quality review

Visually inspected raw 20 ms power-envelope overlays and candidate-aligned causal octave-band response envelopes at 500/1000/2000/4000 Hz, including extended tails through 4.7 seconds.

- Raw sweep envelopes closely overlap; whole-recording RMS spread is approximately 0.068 dB. This is a recording-consistency diagnostic, not calibrated SNR or proof of acoustic validity.
- Main decay envelopes agree. Descriptive median per-bin ranges across the five runs in the 40–350 ms window are 1.59/1.03/0.67/0.78 dB across the four bands; maximum ranges are 3.83/2.34/1.24/1.16 dB. This fixed diagnostic window approaches the background at 500 Hz in this batch; the spread is not a validated acceptance threshold.
- Raw background fluctuates, but no major repeat-specific late band-energy rise comparable to living-room run 005 is apparent. Half-second recovered-tail power-window ranges are at most 2.0 dB across the reviewed bands/runs.
- Main decays approach background well before the five-second post-window ends, roughly 0.4–0.9 seconds after the candidate depending on band. This is a plot observation, not a reverberation-time estimate.
- The unchanged exploratory screen still flags background-biased integration/endpoint sensitivity at 500–1000 Hz and curved early decay fits throughout. No room T20 is accepted and no cross-room comfort/furniture ranking is supported.

## Decision

Keep all five; no immediate rerun is indicated by this recording-quality review. No averaging, trimming, or formal exclusion. These are usable exploratory recordings, not validated reverberation measurements; noise-aware decay fitting remains necessary and later validation may require return captures. No further playback is scheduled.

## Evidence

Parent `capture.json`, `capture.log`, `plan.json`, `verification.json`, and original note source; `analyses.json`; individual screen logs and `screens.json`; `review_waveforms.py`, `waveforms.json`, `waveforms.png`; `integrity.json`.
