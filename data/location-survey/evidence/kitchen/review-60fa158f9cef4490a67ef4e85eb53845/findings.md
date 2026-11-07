# Kitchen P1 recording-quality review

## Placement follow-up

After capture, the user identified the surface as the kitchen table and said they will remember the exact position. No measured coordinates, orientation, photograph, or physical mark has been supplied. This supplements the original per-run notes without rewriting their archived snapshots. Earlier setup recordings remain unassigned to a room.

## Recommendation

Keep all five recordings. No acquisition defect or major repeat-specific decay anomaly was identified that warrants rerunning this batch now. Moving to the next location is reasonable for an exploratory location survey, with the caveat that these are not accepted reverberation measurements. Noise-aware fitting and direct-sound/early-decay curvature remain unresolved, and later validation could still require a return capture. Do not treat this review as an acoustic acceptance procedure or furniture-comparison baseline.

## Checks performed

- All five source captures previously passed finalization, label/note consistency, hash, clipping, and callback-error checks. Offline impulse recovery now completed individually for all five without audio-device access.
- Visually inspected overlaid raw 20 ms power envelopes and candidate-aligned causal octave-band recovered-response envelopes at 500/1000/2000/4000 Hz, including the extended tail through 4.7 seconds. No listening playback was performed.
- Raw sweep envelopes closely overlap. Whole-recording RMS spread is about 0.052 dB; this is only a consistency diagnostic, not acoustic SNR or evidence of unchanged room acoustics.
- Early decay envelopes also closely overlap. In a post-hoc 40–350 ms diagnostic window, median per-bin ranges across all five runs are 0.93/0.58/0.52/0.38 dB at 500/1000/2000/4000 Hz. Largest individual-bin ranges are 3.10/2.21/1.30/1.34 dB. These are descriptive comparisons, not validated acceptance thresholds.
- No delayed low-frequency energy swell comparable to the previously flagged setup capture is apparent. The main decay settles near background by roughly 0.7–1.0 seconds after the candidate; the five-second post-sweep window does not appear to truncate the visible tail.
- Background varies: raw pre/late-window RMS spans approximately −58.2 to −55.8 dBFS. Run 003 has a modest 2 kHz late-tail bump around 3.5 seconds; its diagnostic half-second tail-window spread is 3.1 dB. The 4 kHz background differs among repeats and rises during run 005. These observations require care in choosing noise-estimation windows; they do not establish contamination of the main decay or justify deleting a whole run.
- Peak-bin-to-conservative-late-window contrasts over all five runs are approximately 43.0–43.5/50.0–51.6/59.0–62.9/62.8–69.3 dB across the four bands. These are uncalibrated diagnostic contrasts, not validated acoustic SNR.

## Remaining analysis limitation

The unchanged exploratory screen flags uncompensated backward integration in every run. At 500 Hz it integrates background into an implausibly long apparent decay; 1 kHz also depends on integration endpoint/noise treatment. At 2–4 kHz there is pronounced early curvature despite repeatable envelopes. Repeating the same captures is not demonstrated to fix these common analysis/geometry limitations. No numerical T20 is accepted or reported as a room result.

No automatic high/low rejection, averaging, trimming, or formal exclusion was applied. All raw files and independent recovery outputs are retained.

## Tooling

REW was launched for a proposed independent cross-check and its version queried, but the user clarified that the workflow is moving away from REW. No kitchen capture was imported into REW; no REW measurement/playback or numerical analysis was requested for this batch. The conclusions above use only the custom offline recovery and local SciPy diagnostics. Do not launch REW for routine review without discussing it with the user.

## Evidence

- `analyses.json`: individual recovery paths/status.
- `screens.json`: five existing exploratory screen outputs and per-run logs.
- `review_waveforms.py`, `waveforms.json`, `waveforms.png`: raw/IR overlay and extended-tail diagnostics.
- Parent `verification.json`: acquisition, label, source-hash, and volume-restoration evidence.
- `integrity.json`: post-review source/output hash checks.
