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

## Example reports

Illustrative before/after readings from five captures per room at each date. Lower values mean less lingering sound; they do not isolate furnishing effects.

![Example room-reverberation comparison](docs/images/reverb-comparison.svg)

<details>
<summary>More example plots</summary>

![Example octave-band comparison](docs/images/frequency-comparison.png)

![Example office decay curves: blue dashed before, orange solid after](docs/images/office-decay.png)

</details>

## Data privacy

Recordings and generated reports stay local and Git-ignored. Selected report images and historical path-sanitized survey metadata are included.

**Older commits still contain survey audio.** Removing it from the latest revision does not erase Git history; a clean-history release is still needed before treating this as an audio-free public repository.
