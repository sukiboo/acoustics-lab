# Acoustics lab

A local-first macOS CLI for room-acoustics sweep capture and experimental analysis using laptop speakers and a microphone.

- Record separate, bounded sweeps with capture settings, hashes, and audit logs.
- Save, restore, and verify output volume/mute without changing microphone gain.
- Recover provisional impulse responses offline, without playback or device access.

**Experimental:** not a calibrated sound-level meter or certified whole-room reverberation tool. Decay estimates and report plots currently come from separate offline analysis, not the production CLI.

## Quick start

Python 3.11+ and [uv](https://docs.astral.sh/uv/) required.

```sh
uv sync --locked
.venv/bin/acoustics devices
.venv/bin/acoustics validate-config --config config/macbook.toml
```

These commands do not play or record audio. Match the exact device names in the profile before capturing; playback requires explicit arming and a chosen output volume.

See the [usage guide](docs/usage.md) for capture commands, safety limits, saved files, and validation status.

## How to run

Preview a five-recording batch without playing sound:

```sh
.venv/bin/acoustics capture --config config/macbook.toml \
  --session survey --room office --position P1 --condition as-is \
  --count 5 --volume 50 --dry-run
```

| Parameter | What it does |
| --- | --- |
| `--config FILE` | Loads device names, channels, sweep settings, and recording windows from a TOML profile. |
| `--session survey` | Groups recordings into a named measurement session. |
| `--room office` | Labels the room. |
| `--position P1` | Labels the laptop position; it does not detect or restore physical placement. |
| `--condition as-is` | Labels the room state, such as `before` or `after`. |
| `--count 5` | Records five separate sweeps, without averaging. |
| `--volume 50` | Temporarily sets output volume to 50% and unmutes; restores and verifies the original state afterward. It does not change microphone gain. |
| `--dry-run` | Shows the plan without playback, recording, or capture-file creation. |
| `--output DIR` | Optional storage root; defaults to `results/custom/`. |
| `--notes FILE` | Optional UTF-8 notes copied into each recording's files. |
| `--json` | Optional machine-readable command output. |
| `--arm` | Skips the interactive confirmation for an explicitly approved batch; cannot be combined with `--dry-run`. |

**To record:** remove `--dry-run`, keep the room quiet and laptop still, then type `ARM` when prompted. This plays sound and records the microphone. Use a comfortable volume; 50% is an example, not a calibrated sound level.

The supplied profile uses ten-second, 200–8000 Hz sweeps at 48 kHz, with two seconds recorded before and five seconds afterward. Separate recordings have a three-second gap. Change these acquisition settings in the TOML profile, not the room/condition labels.

Recordings are saved under `results/custom/survey/office/P1/as-is/run-NNN/`. Recover an impulse response from one completed run without playback:

```sh
.venv/bin/acoustics analyze results/custom/survey/office/P1/as-is/run-001
```

`analyze` reads that run directory; it does not calculate reverberation estimates or generate the example reports below.

## Example reports

Illustrative before/after readings from five captures per room at each date. Lower values mean less lingering sound; they do not isolate furnishing effects.

![Example room-reverberation comparison](docs/images/reverb-comparison.svg)

<details>
<summary>More example plots</summary>

![Example octave-band comparison](docs/images/frequency-comparison.png)

![Example office decay curves: blue dashed before, orange solid after](docs/images/office-decay.png)

</details>
