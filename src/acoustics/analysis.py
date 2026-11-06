from dataclasses import asdict
import json
import math
from pathlib import Path
from uuid import uuid4

import numpy as np
import soundfile as sf

from acoustics.config import load_config
from acoustics.constants import (
    CAPTURE_INPUT_FILES,
    ESS_WAVEFORM_KIND,
    IMPULSE_ALGORITHM,
    IMPULSE_PRE_PEAK_SECONDS,
    RAW_TAIL_DIAGNOSTIC_SECONDS,
    SCHEMA_VERSION,
    WAV_SUBTYPE,
)
from acoustics.impulse import convolution_frames, linear_convolve, make_inverse
from acoustics.inspection import inspection_svg
from acoustics.storage import runtime_provenance, sha256, utc_now, write_json, write_text, write_wav


def load_capture(path: Path):
    status = json.loads((path / "capture-status.json").read_text(encoding="utf-8"))
    if status.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("Unsupported capture-status schema")
    if status.get("files_finalized") is not True or status.get("acquisition") != "complete":
        raise ValueError("Offline recovery requires a complete, finalized capture; raw files are unchanged")
    if status.get("callback_flags") != [] or status.get("batch_stop_reason"):
        raise ValueError("Capture has stream or volume-change flags; resolve acquisition quality before recovery")
    hashes = {"capture-status.json": sha256(path / "capture-status.json")}
    for name in CAPTURE_INPUT_FILES:
        digest = sha256(path / name)
        if digest != status.get("sha256", {}).get(name):
            raise ValueError(f"Missing or mismatched acquisition hash: {name}")
        hashes[name] = digest
    config = load_config(path / "acquisition-config.toml")
    convolution_frames(config.total_frames, config.sweep_frames)
    metadata = json.loads((path / "metadata.json").read_text(encoding="utf-8"))
    if metadata.get("schema_version") != SCHEMA_VERSION or metadata.get("config") != asdict(config):
        raise ValueError("Capture metadata/configuration disagree or use an unsupported schema")
    waveform = metadata.get("waveform", {})
    expected = {
        "kind": ESS_WAVEFORM_KIND,
        "phase_start_radians": 0,
        "sweep_start_frame": config.pre_frames,
        "sweep_frames": config.sweep_frames,
        "playback_channels": config.audio.output_channel,
        "active_channel_one_based": config.audio.output_channel,
        "excitation_file": "excitation.wav",
        "excitation_sha256": hashes["excitation.wav"],
    }
    if any(waveform.get(key) != value for key, value in expected.items()):
        raise ValueError("Unsupported waveform or inconsistent sweep placement/channel metadata")
    if any(status.get(key) != config.total_frames for key in ("requested_frames", "captured_frames")):
        raise ValueError("Capture-status frame counts disagree with the acquisition configuration")
    if status.get("actual_stream_sample_rate") != config.audio.sample_rate:
        raise ValueError("Recorded stream sample rate disagrees with the acquisition configuration")
    audio = {}
    for name, channels in (
        ("excitation.wav", config.audio.output_channel),
        ("submitted-output.wav", config.audio.output_channel),
        ("recording.wav", 1),
    ):
        info = sf.info(path / name)
        if (
            info.frames != config.total_frames or info.channels != channels
            or info.samplerate != config.audio.sample_rate or info.subtype != WAV_SUBTYPE
        ):
            raise ValueError(f"Unexpected frames, channels, sample rate, or sample format: {name}")
        audio[name], _ = sf.read(path / name, dtype="float32", always_2d=True)
        if not np.isfinite(audio[name]).all():
            raise ValueError(f"Nonfinite samples in {name}")
    excitation = audio["excitation.wav"]
    if not np.array_equal(excitation, audio["submitted-output.wav"]):
        raise ValueError("Submitted output differs from the archived excitation; recovery is blocked")
    end = config.pre_frames + config.sweep_frames
    if (
        np.any(excitation[:config.pre_frames]) or np.any(excitation[end:])
        or np.any(excitation[:, :config.audio.output_channel - 1])
    ):
        raise ValueError("Unexpected signal outside the configured sweep/channel")
    recording = audio["recording.wav"][:, 0]
    peak = float(np.max(np.abs(recording)))
    if peak == 0 or peak >= config.safety.clip_threshold:
        raise ValueError("Recording is silent or reaches the acquisition clipping threshold")
    return config, excitation[config.pre_frames:end, -1].copy(), recording.copy(), hashes


def raw_levels(samples):
    peak = float(np.max(np.abs(samples)))
    rms = float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))
    return {
        "frames": len(samples),
        "peak_dbfs": 20 * math.log10(peak) if peak else None,
        "rms_dbfs": 20 * math.log10(rms) if rms else None,
    }


def analyze_run(path: Path, arrival_min_seconds: float, arrival_max_seconds: float):
    path = path.resolve()
    if (
        not math.isfinite(arrival_min_seconds) or not math.isfinite(arrival_max_seconds)
        or arrival_min_seconds >= arrival_max_seconds
    ):
        raise ValueError("Arrival search bounds must be finite and increasing")
    config, sweep, recording, source_hashes = load_capture(path)
    sample_rate = config.audio.sample_rate
    zero_frame = config.pre_frames + len(sweep) - 1
    full_overlap_start = len(sweep) - 1
    full_overlap_end = len(recording)
    search_start = zero_frame + math.ceil(arrival_min_seconds * sample_rate)
    search_end = zero_frame + math.floor(arrival_max_seconds * sample_rate) + 1
    if not full_overlap_start <= search_start < search_end <= full_overlap_end:
        raise ValueError(
            "Arrival search must contain samples and stay within the full-overlap delay range "
            f"[{(full_overlap_start - zero_frame) / sample_rate:.6f}, "
            f"{(full_overlap_end - 1 - zero_frame) / sample_rate:.6f}] seconds"
        )
    analysis_path = path / "analysis" / f"{IMPULSE_ALGORITHM}-{uuid4().hex}"
    analysis_path.mkdir(parents=True)
    status_path = analysis_path / "analysis-status.json"
    status = {
        "schema_version": SCHEMA_VERSION,
        "state": "running",
        "created_at": utc_now(),
        "algorithm": IMPULSE_ALGORITHM,
        "acoustic_validity": "unvalidated diagnostic; no reverberation metrics",
    }
    write_json(status_path, status)
    try:
        settings = {
            "algorithm": IMPULSE_ALGORITHM,
            "arrival_min_seconds": arrival_min_seconds,
            "arrival_max_seconds": arrival_max_seconds,
            "inspection_pre_peak_seconds": IMPULSE_PRE_PEAK_SECONDS,
            "raw_tail_diagnostic_seconds": RAW_TAIL_DIAGNOSTIC_SECONDS,
            "computation_dtype": "float64",
            "wav_subtype": WAV_SUBTYPE,
        }
        write_json(analysis_path / "analysis-config.json", settings)
        write_json(analysis_path / "provenance.json", {
            "source_run": str(path),
            "source_sha256": source_hashes,
            "runtime": runtime_provenance(),
        })
        inverse, inverse_metadata = make_inverse(sweep, config.sweep.start_hz, config.sweep.end_hz)
        reference = linear_convolve(sweep, inverse)
        response = linear_convolve(recording, inverse)
        candidate = search_start + int(np.argmax(np.abs(response[search_start:search_end])))
        window_start = max(full_overlap_start, candidate - round(IMPULSE_PRE_PEAK_SECONDS * sample_rate))
        window_end = full_overlap_end
        tail_frames = min(round(RAW_TAIL_DIAGNOSTIC_SECONDS * sample_rate), len(recording))
        diagnostics = {
            "recording": raw_levels(recording),
            "nominal_pre_sweep": raw_levels(recording[:config.pre_frames]),
            "last_recorded_window": raw_levels(recording[-tail_frames:]),
            "reference_center_amplitude": float(reference[len(sweep) - 1]),
            "candidate_signed_amplitude": float(response[candidate]),
            "candidate_at_search_boundary": candidate in (search_start, search_end - 1),
            "note": "Raw windows are not validated noise estimates or SNR; latency and remaining decay may contaminate them",
        }
        impulse_metadata = {
            "schema_version": SCHEMA_VERSION,
            "algorithm": IMPULSE_ALGORITHM,
            "sample_rate": sample_rate,
            "inverse": inverse_metadata,
            "full_response_frames": len(response),
            "convolution_fft_frames": convolution_frames(len(recording), len(inverse))[1],
            "zero_delay_frame": zero_frame,
            "time_axis_formula": "delay_seconds = (frame - zero_delay_frame) / sample_rate",
            "time_reference": "Nominal sweep submission start; includes uncorrected audio-system latency",
            "full_overlap_frames_half_open": [full_overlap_start, full_overlap_end],
            "full_overlap_note": "Complete finite-inverse overlap only; does not establish a usable room-decay interval",
            "candidate_search_frames_half_open": [search_start, search_end],
            "candidate_peak_frame": candidate,
            "candidate_delay_seconds": (candidate - zero_frame) / sample_rate,
            "candidate_note": "Largest absolute sample within the configured search; not a validated direct arrival or proof of sweep detection",
            "inspection_window": {
                "file": "impulse-window.wav",
                "source_frames_half_open": [window_start, window_end],
                "candidate_peak_frame": candidate - window_start,
                "zero_delay_frame": zero_frame - window_start,
                "seconds_after_candidate": (window_end - 1 - candidate) / sample_rate,
                "note": "Unnormalized inspection/IR-import window; ends before incomplete inverse overlap, not at a validated noise intersection",
            },
            "amplitude_scaling": "No recording or response peak normalization; inverse has unit isolated-reference-peak gain",
            "processing": "No filtering, denoising, resampling, clock-drift correction, or harmonic separation",
            "wav_precision": "Float32 export of float64 computation; values are not calibrated SPL",
            "validation": "Offline suite covers ideal integer-delay/gain and linear convolution; real-device and independent REW import validation remain pending",
            "decay_metrics": None,
        }
        for name, data in (
            ("inverse-filter.wav", inverse),
            ("reference-response.wav", reference),
            ("impulse-response.wav", response),
            ("impulse-window.wav", response[window_start:window_end]),
        ):
            write_wav(analysis_path / name, data, sample_rate)
        write_json(analysis_path / "impulse-metadata.json", impulse_metadata)
        write_json(analysis_path / "diagnostics.json", diagnostics)
        write_text(analysis_path / "inspection.svg", inspection_svg(
            recording, reference, response[window_start:window_end], sample_rate, candidate - window_start,
        ))
        write_text(analysis_path / "report.md", "\n".join([
            "# Provisional impulse-response inspection", "",
            "Offline file processing only. No playback, recording, device queries, or volume changes.", "",
            "**Not a validated room impulse response. No T20 or other reverberation estimate.**", "",
            f"- Algorithm: `{IMPULSE_ALGORITHM}`.",
            f"- Candidate peak delay: {(candidate - zero_frame) / sample_rate:.6f} s relative to nominal sweep submission.",
            f"- Candidate at search boundary: {diagnostics['candidate_at_search_boundary']}.",
            "- The candidate can be a reflection, artifact, or noise peak; it is not an established direct arrival.",
            "- The full convolution and inverse/reference kernels are preserved as float32 WAVs.",
            "- `impulse-window.wav` retains pre-peak data and does not normalize amplitude.",
            "- Timing/scaling and the exact crop are documented in `impulse-metadata.json`.",
            "- [Diagnostic plot](inspection.svg): raw recording, reference kernel, and recovered-window min/max envelopes.",
            "- Raw pre-sweep and end-window levels are diagnostics, not validated noise-floor or SNR estimates.",
            "- Clock drift, nonlinear responses, microphone processing, and insufficient tail duration remain unresolved.",
            "- Ideal integer-delay/gain and linear-convolution checks are covered by the offline suite, not proof of room-response validity.",
            "- Real-device and independent REW import cross-checks remain required before acoustic interpretation.", "",
        ]))
        for name, digest in source_hashes.items():
            if sha256(path / name) != digest:
                raise ValueError(f"Source changed during analysis: {name}; outputs must not be used")
        status.update(
            state="complete", ended_at=utc_now(),
            sha256={item.name: sha256(item) for item in sorted(analysis_path.iterdir()) if item != status_path},
        )
        write_json(status_path, status, replace=True)
    except BaseException as error:
        status.update(state="failed", ended_at=utc_now(), reason=f"{type(error).__name__}: {error}")
        write_json(status_path, status, replace=True)
        raise
    return {
        "path": str(analysis_path),
        "state": status["state"],
        "candidate_delay_seconds": impulse_metadata["candidate_delay_seconds"],
        "acoustic_validity": status["acoustic_validity"],
        "decay_metrics": None,
    }
