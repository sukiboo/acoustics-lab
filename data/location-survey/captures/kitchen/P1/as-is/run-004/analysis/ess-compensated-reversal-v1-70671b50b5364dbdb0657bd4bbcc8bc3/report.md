# Provisional impulse-response inspection

Offline file processing only. No playback, recording, device queries, or volume changes.

**Not a validated room impulse response. No T20 or other reverberation estimate.**

- Algorithm: `ess-compensated-reversal-v1`.
- Candidate peak delay: 0.181417 s relative to nominal sweep submission.
- Candidate at search boundary: False.
- The candidate can be a reflection, artifact, or noise peak; it is not an established direct arrival.
- The full convolution and inverse/reference kernels are preserved as float32 WAVs.
- `impulse-window.wav` retains pre-peak data and does not normalize amplitude.
- Timing/scaling and the exact crop are documented in `impulse-metadata.json`.
- [Diagnostic plot](inspection.svg): raw recording, reference kernel, and recovered-window min/max envelopes.
- Raw pre-sweep and end-window levels are diagnostics, not validated noise-floor or SNR estimates.
- Clock drift, nonlinear responses, microphone processing, and insufficient tail duration remain unresolved.
- Ideal integer-delay/gain and linear-convolution checks are covered by the offline suite, not proof of room-response validity.
- Real-device and independent REW import cross-checks remain required before acoustic interpretation.
