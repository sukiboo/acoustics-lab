# Usage and validation guide

See the [project overview](../README.md) for a short introduction and example reports. Commands below run from the repository root.

A local-first CLI for reproducible room-acoustics sweep capture and reverberation experiments.

Designed for exploratory measurements with built-in laptop speakers and microphones. The current capture and volume-management workflow targets macOS; it is not a calibrated sound-level meter.

## Current implementation

The `acoustics` CLI implements device discovery, profile validation, dry-run planning, bounded level checks, separate sweep recordings, and provisional offline impulse-response recovery.

**Experimental software, not validated reverberation analysis.** The last recorded offline suite run passed all 65 tests, including 19 analysis tests covering ideal integer delay/gain, inverse weighting, direct-convolution agreement, integrity checks, and silent CLI operation. These checks do not validate physical room responses. Separate REW WAV round-trip checks preserved samples, polarity, gain, and rate for a synthetic IR and recovered inspection windows; REW added zero padding and set the peak to time zero. REW numerical decay export now works for imported IRs, but independent noise-aware decay agreement and acoustic validity remain unestablished. Full-length live sweeps and separate three- and five-capture batches completed; normal-success restoration from both muted and unmuted original states was verified. Real-device cancellation/failure restoration and acoustic calibration still need validation. T20 analysis, an automated REW export command, exclusions, and comparison reports are not implemented. Successful file processing is not proof of a valid room measurement.

## Setup

From this project directory, using Python 3.11 or newer and [uv](https://docs.astral.sh/uv/):

```sh
uv sync --locked
```

This creates `.venv` and installs the CLI and locked dependencies locally. It does not play or record audio. Do not install dependencies during a measurement batch.

## Configure without playback

```sh
.venv/bin/acoustics devices
.venv/bin/acoustics validate-config --config config/macbook.toml
```

Edit `config/macbook.toml` to use the **exact** host API and device names printed by `devices`. The supplied names are examples for built-in MacBook Pro devices; check the inventory on your machine. The tool rejects absent or ambiguous matches and never falls back to default devices.

Channels are one-based: the initial profile selects microphone channel 1 and output channel 2, intended to be the right speaker. Channel mapping still needs confirmation. Other opened output channels receive zeros.

`validate-config` is offline: it checks values, not hardware support. Device listing, format checks, and dry runs do not open playback/recording streams. They do not establish that duplex recording works.

```sh
.venv/bin/acoustics capture --config config/macbook.toml \
  --session empty-room --room R1 --position P1 --condition A1 \
  --count 3 --dry-run
```

This prints the resolved devices, settings, approximate duration, and intended output directory without creating capture files. `--json` is available on each command; progress and prompts go to stderr.

## Playback and recording

**The commands in this section emit sound and record the microphone. Do not run them until the room and operator are ready.**

Before arming:

1. Confirm built-in speaker/microphone selection and comfortable system volume.
2. Set microphone mode to Standard where macOS exposes it. The tool does not inspect or disable processing.
3. Grant microphone permission to the terminal/Python host when prompted. A first permission prompt can interfere with timing; treat initial runs as setup checks.
4. Silence notifications and other noise sources. Keep the laptop and operator still.
5. Close other applications that might play audio. The tool's lock prevents overlapping `acoustics` processes, not unrelated applications.

Choose a suitable test volume and set the shell variable `TEST_VOLUME` to that integer percentage. No default or optimum is assumed. Start with one short level check:

```sh
.venv/bin/acoustics check-levels --config config/macbook.toml --volume "$TEST_VOLUME"
```

The tool shows its plan and requires typing `ARM`. A level check uses a one-second sweep with the profile's pre/post recording windows, not continuous noise. It saves raw data under `results/custom/level-checks/setup/setup/level-check/` and reports microphone peak/RMS dBFS. Those numbers are not calibrated SPL or an automatic “level OK” verdict.

For agent-driven operation, `--arm` replaces the interactive prompt **after the user has approved the batch**:

```sh
.venv/bin/acoustics capture --config config/macbook.toml \
  --session setup-pilot --room R1 --position P1 --condition A1 \
  --count 3 --volume "$TEST_VOLUME" --arm
```

Use a setup session until capture and later analysis have been validated. Do not immediately collect a furniture-comparison baseline.

`--volume PERCENT` is required for playback (1–100), but optional for a dry run. The agent chooses it for the approved test; the CLI does not search for an optimum or automatically increase levels. The system default output must match the selected speaker because macOS volume commands affect the default output. Do not switch audio outputs during a batch.

Optional flags:

- `--notes path/to/room-notes.md`: snapshot UTF-8 notes about geometry, operator position, treatment, microphone mode, and room state into every run.
- `--output /absolute/private/directory`: change the capture root. Relative paths resolve against the current working directory.
- `--session NAME`: select a session for either capture or level checks.
- `--json`: machine-readable result on stdout.

Identifiers allow ASCII letters, digits, underscores, and hyphens, starting with a letter or digit. Existing run directories are never reused; numbering advances to the next free `run-NNN`.

### Bounds and stopping

The initial profile uses 48 kHz, a 200–8,000 Hz exponential sweep, a ten-second sweep duration, and a −18 dBFS **peak**, with two seconds recorded before the sweep and five seconds afterward. Its digital level convention differs from REW's displayed sweep setting. The CLI temporarily applies the explicit test output volume and unmutes playback. It never changes microphone gain.

**Volume policy:** The operator or an authorized agent chooses a conservative test level and announces it before playback. Respect quiet hours and keep the level fixed within matched measurements. No percentage is a prescribed optimum or a calibrated sound-pressure level. The CLI saves the original volume/mute state, applies the requested level, then restores and verifies the original state in a cleanup block, including after failure or cancellation. An unreadable original state prevents playback. Restoration failures produce an error and require attention; the CLI does not silently claim success.

A live batch starting muted exposed a macOS behavior: changing the volume after muting can unmute the output. That batch required a separate, verified mute restoration. The setter now reapplies mute after setting the level. A subsequent complete live batch successfully restored an originally muted state automatically. Failure/cancellation restoration remains physically unverified, and the offline suite has not been rerun for this change.

- Default countdown: five seconds before the batch.
- Separate captures with a configured gap; no averaging.
- Maximum 10 captures per batch, 60 seconds per recording including block padding, and 128 MiB for the main audio buffers.
- Profile output cap: −12 dBFS peak; absolute implementation ceiling: −6 dBFS peak. Neither is an acoustic safety calibration.
- A sample at or above the configured 0.99 absolute input threshold stops the batch for review, as do stream errors, nonfinite samples, or a digitally silent completed recording.
- Ctrl-C or SIGTERM cancels further captures and requests a short fade in a healthy stream. A stalled stream is aborted after the cancellation timeout. Partial captures are retained where possible.
- Forced process termination or power loss can prevent volume restoration; inspect the saved original state and restore manually if needed. A switched default output also blocks restoration to avoid changing a different device.
- Forced termination, power loss, or a storage failure cannot guarantee partial-audio recovery. Inspect the status file; do not treat an unfinished directory as a completed measurement.

A `volume-<batch-id>.json` audit is saved beside the run directories before changing volume. It records original/requested/test/restored settings, operation errors, and restoration verification. Each run's metadata links to it; JSON command output also includes the completed audit. A capture can be complete even when later restoration fails, so check the command exit code and audit as well.

The tool snapshots macOS volume settings before and after each capture where available. A detected change stops the batch. This is a coarse OS snapshot, not per-device gain calibration, and cannot detect settings changed and restored between snapshots.

Exit codes: `0` for operational success, `1` for an acquisition/configuration/storage failure, and `130` for cancellation. Argument syntax errors use argparse's exit code `2`.

## Saved files

```text
results/custom/<session>/<room>/<position>/<condition>/run-NNN/
  acquisition-config.toml
  metadata.json
  excitation.wav
  recording.wav
  submitted-output.wav
  capture-status.json
  room-notes.md              # only when --notes is supplied
```

- `excitation.wav`: exact planned float32 multichannel playback, including silence. One channel carries the sweep; all others are zero.
- `recording.wav`: unnormalized float32 audio from the selected microphone channel. Failed/cancelled runs can contain only a prefix or no frames.
- `submitted-output.wav`: callback output buffers through the captured prefix, including a cancellation fade if used. This does not prove that every buffer was played; aborts may discard buffered output.
- `acquisition-config.toml`: effective settings, including the shorter sweep for a level check.
- `metadata.json`: device selections, waveform placement, initial volume snapshot, package/source versions and hashes, notes reference, and acquisition conventions.
- `capture-status.json`: completion state, frame counts, callback times/status, capture levels, final volume snapshot, file hashes, and `files_finalized` flag.

Recordings are padded with less than one 1,024-frame block of additional post-sweep silence so callbacks have fixed sizes. Metadata records the exact frame counts. Do not infer the arrival time from the planned sweep offset: acoustic and device latency remain present in the recording.

Only regard file persistence as complete when `files_finalized` is true. Even then, require `acquisition: complete` for a full capture; acoustic review remains pending. Files are finalized atomically, and finalized raw audio/configuration is not modified by later commands. The active status file is updated during acquisition/finalization.

## Offline impulse-response inspection

Capture and offline analysis do not require REW. The REW cross-checks described here are historical validation experiments, not part of the routine workflow.

This command processes existing files only. It does not import the audio-device backend, query devices, open streams, or change volume:

```sh
.venv/bin/acoustics analyze /path/to/run-001 --json
```

It requires a complete, finalized capture with matching file hashes, configuration, sample rate, frame counts, and sweep/channel metadata. Submitted output must match the archived excitation. Partial captures, clipping, digital silence, nonfinite data, stream flags, and recorded volume changes are rejected without changing raw files.

Each invocation creates a new `analysis/ess-compensated-reversal-v1-<id>/` directory inside the capture. It contains:

- `analysis-config.json`, `provenance.json`, and `analysis-status.json`: effective options, source hashes/code provenance, completion state, and output hashes. Check `state: complete`; interrupted or failed output is not usable.
- `impulse-response.wav`: the full, untrimmed linear-convolution result.
- `inverse-filter.wav` and `reference-response.wav`: inverse filter and finite-bandwidth reference kernel.
- `impulse-window.wav`: an unnormalized inspection window retaining up to 100 ms before the candidate peak. A REW WAV round trip preserved this window's samples in one checked capture; it is not a validated room-decay input.
- `impulse-metadata.json`: inverse normalization, time origin, candidate search interval, crop bounds, and limitations.
- `diagnostics.json`, `inspection.svg`, and `report.md`: raw level diagnostics, min/max-envelope plots, and caveats. No reverberation time is calculated.

The candidate search defaults to 0–1 seconds after nominal sweep submission. Adjust it explicitly with `--arrival-min-seconds` and `--arrival-max-seconds`; the entire interval must fit within complete inverse-filter overlap. The largest absolute sample in this window is only a **candidate peak**, not an established direct arrival or proof of sweep detection. Its delay includes audio-system timing and must not be converted into a room distance.

### Recovery conventions

For an archived sweep `x[n]` of length `N`, the inverse is:

```text
q[k] = x[N-1-k] * exp(-k * log(f_end/f_start) / N) / C
C = sum(x[n]^2 * exp(-(N-1-n) * log(f_end/f_start) / N))
```

This exponential compensation follows the sweep's frequency schedule. The normalization makes `(x * q)[N-1]` equal to one; it does not peak-normalize the recording or recovered response. Recovery is the system response convolved with a tapered, finite-bandwidth reference kernel—not an ideal impulse or a calibrated pressure response.

FFT convolution is padded to preserve all `recording_frames + N - 1` samples. Computation uses float64; WAV exports use float32. The zero-delay index is `sweep_start_frame + N - 1`. Complete inverse overlap spans full-response frames `[N - 1, recording_frames)`; this is a computational boundary, not a validated noise intersection or decay limit. Pre-arrival artifacts and incomplete-overlap edges remain in the full response.

Analysis is bounded to 4,194,304 FFT frames; larger captures are rejected rather than allocating unbounded working memory. No clock-drift correction, harmonic separation, noise compensation, or decay fitting is applied. Raw pre-sweep/end-window levels are not validated noise floors or SNR. Ideal integer-delay/gain and linear-convolution checks pass. REW WAV round-trip checks cover file interoperability only: request `normalised=false&windowed=false`, decode big-endian float32 percent values and divide by 100, account for added zero padding, and use the returned time origin. In the checked files REW placed the peak at zero; the original nominal-submission timing remains in `impulse-metadata.json`. Fractional-delay accuracy, clock mismatch, nonlinear responses, realistic noise/tail handling, and independent decay-analysis agreement still require validation before acoustic interpretation.

## Privacy and publishing

Recordings may contain private speech or household sounds. Metadata and error reports can contain absolute filesystem paths, device details, timestamps, and operator notes. The tool does not upload files, but output inside a cloud-synced folder can still sync independently of Git.

This repository contains source code, synthetic offline tests, dependency files, a generic device profile, documentation, selected example images, and [historical path-sanitized survey metadata](../data/location-survey/README.md). WAV files are no longer tracked in the current revision and remain local. The historical export manifests and verification reports describe the earlier complete snapshot; a fresh clone does not contain its audio and cannot rerun those capture analyses without separately supplied recordings.

**Older commits still contain the original survey audio.** Untracking files and adding ignore rules do not remove them from Git history. Local speech screening is not a guarantee that recordings contain no private sounds. Do not make this existing history public on the assumption that it is audio-free.

`.gitignore` allows reviewed project files, selected report images, and the non-audio historical survey export. Original `results/`, compiled `reports/`, audio, local planning notes, private profiles, environment files, and common key files remain excluded. Room labels, timestamps, device details, and limited operator notes remain in the historical metadata. Further data exports require separate review and approval.

Before committing or publishing, inspect the staged files and commit metadata. Ignore rules are a safeguard, not a secret scanner: they can be overridden and do not protect already tracked files. Do not commit credentials or identifying local paths. Commit recordings or room-specific data only with explicit approval and a documented privacy review, as for the survey snapshot. Use a GitHub noreply address if you do not want a personal email in commit history.

## Offline tests

```sh
.venv/bin/python -m unittest discover -s tests -v
```

The suite uses the standard library's `unittest`, replaces the audio stream backend, and writes temporary files. It does not play sound, record the microphone, or change system volume. It covers configuration, waveforms, storage, simulated capture failures/cancellation, CLI batch behavior, and provisional impulse recovery. A fresh-process analysis check blocks audio-module imports and volume queries.

Run only the analysis checks with:

```sh
.venv/bin/python -m unittest discover -s tests -p test_analysis.py -v
```

The last recorded synthetic delay/gain run covered 44.1, 48, and 96 kHz and sweeps from 0.1 to 6 seconds. The longest test case follows the supplied profile's duration; the suite has not been rerun since the profile changed to a 10-second sweep and five-second post-sweep window. Preset acceptance limits are exact sample recovery for integer delays, `1e-6` absolute gain error, and `1e-7` absolute/relative tolerance for float32 waveform comparisons against direct convolution. FFT arithmetic and inverse coefficients use tighter float64 tolerances specified in `tests/test_analysis.py`. These checks do not establish fractional-delay accuracy, real-time performance, acoustic validity, or a detection threshold for furnishing comparisons.

## Next steps

1. With playback approval, confirm comfortable levels, physical channel mapping, microphone processing mode, and reproducible placement.
2. Resolve per-band noise/decay quality and suspected contamination before collecting matched room baselines. Retain separate repeats; do not silently average away anomalies.
3. Verify cancellation/failure restoration with real hardware; normal-success restoration, including an originally muted state, alone does not demonstrate these cases.
4. Extend the initial REW file-interoperability checks to independent decay-analysis comparisons, clock mismatch, nonlinear responses, and realistic noise/tail behavior before accepting decay metrics.
5. Validate octave-band decay fits and reversible treatment sensitivity before comparing furnishings.

Keep positions and acquisition settings reproducible. Do not combine baselines from different tools or settings without demonstrating equivalence.
