import argparse
from dataclasses import asdict
import json
from pathlib import Path
import re
import sys
import time
from uuid import uuid4

from acoustics.config import load_config
from acoustics.constants import (
    BLOCK_SIZE,
    COUNTDOWN_TICK_SECONDS,
    DEFAULT_ARRIVAL_MAX_SECONDS,
    DEFAULT_ARRIVAL_MIN_SECONDS,
    DEFAULT_CONFIG,
    DEFAULT_COUNT,
    DEFAULT_OUTPUT,
    EXIT_CANCELLED,
    EXIT_FAILURE,
    IDENTIFIER_PATTERN,
    MAX_BATCH_COUNT,
    MAX_SYSTEM_VOLUME,
    MIN_TEST_VOLUME,
    SCHEMA_VERSION,
)


def parser():
    root = argparse.ArgumentParser(description="Bounded room-acoustics capture; no decay analysis yet.")
    commands = root.add_subparsers(dest="command", required=True)
    devices = commands.add_parser("devices", help="List devices without playback or recording")
    devices.add_argument("--json", action="store_true")
    validate = commands.add_parser("validate-config", help="Validate a profile offline")
    validate.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    validate.add_argument("--json", action="store_true")
    analyze = commands.add_parser("analyze", help="Offline provisional impulse recovery; never opens audio devices")
    analyze.add_argument("run", type=Path, help="Complete, finalized capture directory")
    analyze.add_argument("--arrival-min-seconds", type=float, default=DEFAULT_ARRIVAL_MIN_SECONDS)
    analyze.add_argument("--arrival-max-seconds", type=float, default=DEFAULT_ARRIVAL_MAX_SECONDS)
    analyze.add_argument("--json", action="store_true")
    for name in ("capture", "check-levels"):
        command = commands.add_parser(name)
        command.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
        command.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
        command.add_argument("--notes", type=Path, help="UTF-8 room/operator/treatment notes to snapshot")
        command.add_argument("--json", action="store_true")
        command.add_argument(
            "--volume", type=int,
            help="Required for playback: test output volume percent; original volume/mute restored afterward",
        )
        mode = command.add_mutually_exclusive_group()
        mode.add_argument("--arm", action="store_true", help="Approve this finite batch without a prompt")
        mode.add_argument("--dry-run", action="store_true", help="Plan only; no streams or files")
        if name == "capture":
            for label in ("session", "room", "position", "condition"):
                command.add_argument(f"--{label}", required=True)
            command.add_argument("--count", type=int, default=DEFAULT_COUNT)
        else:
            command.add_argument("--session", default="level-checks")
            command.set_defaults(room="setup", position="setup", condition="level-check", count=1)
    return root


def emit(data, json_output):
    if json_output:
        print(json.dumps(data, allow_nan=False))
    else:
        print(json.dumps(data, indent=2, allow_nan=False))


def announce(message):
    print(message, file=sys.stderr, flush=True)


def make_plan(args, config, devices):
    if not 1 <= args.count <= MAX_BATCH_COUNT:
        raise ValueError(f"--count must be between 1 and {MAX_BATCH_COUNT}")
    if args.volume is not None and not MIN_TEST_VOLUME <= args.volume <= MAX_SYSTEM_VOLUME:
        raise ValueError(f"--volume must be between {MIN_TEST_VOLUME} and {MAX_SYSTEM_VOLUME}")
    labels = {}
    for label in ("session", "room", "position", "condition"):
        value = getattr(args, label)
        if not re.fullmatch(IDENTIFIER_PATTERN, value):
            raise ValueError(f"--{label} must be 1–64 ASCII letters/digits/hyphens/underscores, starting with a letter or digit")
        labels[label] = value
    parent = args.output.resolve().joinpath(*labels.values())
    duration = (
        config.capture.countdown_seconds + args.count * config.duration_seconds
        + (args.count - 1) * config.capture.gap_seconds
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "operation": args.command,
        "labels": labels,
        "count": args.count,
        "test_volume_percent": args.volume,
        "volume_policy": "Save output volume/mute; apply selected level and unmute; restore and verify after batch",
        "output_parent": str(parent),
        "run_directory_policy": "next unused run-NNN; never overwrite",
        "devices": devices.to_dict(),
        "config": asdict(config),
        "requested_frames_per_capture": config.total_frames,
        "block_size": BLOCK_SIZE,
        "nominal_batch_seconds": duration,
        "timing_note": "Excludes stream setup, file writes, and volume queries",
        "digital_level_convention": "peak dBFS after fade and normalization; not calibrated SPL",
        "notes_source": str(args.notes.resolve()) if args.notes else None,
        "warnings": [
            "Playback changes output volume/mute temporarily; confirm the selected level before arming. Microphone gain is unchanged.",
            "Confirm the named devices are the built-in microphone and speakers.",
            "Microphone mode/processing is not inspected or disabled automatically.",
            "Device format checks do not prove duplex operation or channel mapping.",
            "Results inside a cloud-synced folder may sync independently of this tool.",
            "Impulse recovery is provisional; no validated impulse response or reverberation metrics.",
        ],
    }


def wait_countdown(seconds, cancelled):
    deadline = time.monotonic() + seconds
    while not cancelled.is_set():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        announce(f"Playback starts in {remaining:.0f}s. Ctrl-C cancels.")
        cancelled.wait(min(COUNTDOWN_TICK_SECONDS, remaining))


def volume_changed(before, after):
    return "value" in before and "value" in after and before["value"] != after["value"]


def capture_run(args, plan, config, devices, playback, notes, provenance, expected_volume, cancelled):
    import sounddevice as sd

    from acoustics.capture import record
    from acoustics.devices import resolve_devices
    from acoustics.storage import (
        reserve_run, sha256, utc_now, volume_snapshot, write_json, write_text, write_wav,
    )

    path = reserve_run(Path(plan["output_parent"]))
    announce(f"{path}: preparing {args.command}")
    status_path = path / "capture-status.json"
    status = {"schema_version": SCHEMA_VERSION, "acquisition": "armed", "created_at": utc_now()}
    write_json(status_path, status)
    try:
        refreshed = resolve_devices(config.audio)
        if refreshed != devices:
            raise RuntimeError("Audio device inventory changed after arming; review a new dry run")
        before = volume_snapshot()
        if volume_changed(expected_volume, before):
            raise RuntimeError("OS volume/input-gain settings changed within the batch; re-arm after review")
        write_text(path / "acquisition-config.toml", config.to_toml())
        if notes is not None:
            write_text(path / "room-notes.md", notes)
        write_wav(path / "excitation.wav", playback, config.audio.sample_rate)
        metadata = {
            "schema_version": SCHEMA_VERSION,
            "run_id": path.name,
            "created_at": status["created_at"],
            "operation": args.command,
            "labels": plan["labels"],
            "devices": devices.to_dict(),
            "config": asdict(config),
            "profile_source": str(args.config.resolve()),
            "provenance": provenance,
            "portaudio_version": list(sd.get_portaudio_version()),
            "volume_before": before,
            "volume_control_file": plan.get("volume_control_file"),
            "microphone_mode": "unknown; operator must verify Standard mode",
            "notes_file": "room-notes.md" if notes is not None else None,
            "waveform": {
                "kind": "exponential sine sweep with cosine tapers",
                "phase_start_radians": 0,
                "sweep_start_frame": config.pre_frames,
                "sweep_frames": config.sweep_frames,
                "post_frames_including_block_padding": config.total_frames - config.pre_frames - config.sweep_frames,
                "playback_channels": config.audio.output_channel,
                "active_channel_one_based": config.audio.output_channel,
                "all_other_channels": "zero",
                "excitation_file": "excitation.wav",
                "excitation_sha256": sha256(path / "excitation.wav"),
                "level_convention": "peak amplitude dBFS after fades and normalization",
            },
            "recording": {"channels": 1, "selected_input_channel_one_based": config.audio.input_channel},
            "submitted_output_note": "Callback output buffers, including any cancellation fade; hardware delivery is not verified",
        }
        write_json(path / "metadata.json", metadata)
        status["acquisition"] = "recording" if not cancelled.is_set() else "aborted"
        write_json(status_path, status, replace=True)
        announce(f"{path.name}: recording for approximately {config.duration_seconds:.2f}s; Ctrl-C stops playback.")
        result = record(config, devices, playback, cancelled)
        status.update(result.status)
        # Persist the outcome before writing large files, so interrupted finalization is visible.
        status["files_finalized"] = False
        write_json(status_path, status, replace=True)
        write_wav(path / "recording.wav", result.recording, config.audio.sample_rate)
        write_wav(path / "submitted-output.wav", result.submitted_output, config.audio.sample_rate)
        after = volume_snapshot()
        status["volume_after"] = after
        status["batch_stop_reason"] = (
            "OS volume/input-gain state changed during capture" if volume_changed(before, after) else None
        )
        filenames = ["acquisition-config.toml", "metadata.json", "excitation.wav", "recording.wav", "submitted-output.wav"]
        if notes is not None:
            filenames.append("room-notes.md")
        status["sha256"] = {name: sha256(path / name) for name in filenames}
        status["files_finalized"] = True
        write_json(status_path, status, replace=True)
    except Exception as error:
        status.update(acquisition="failed", reason=f"{type(error).__name__}: {error}", files_finalized=False)
        write_json(status_path, status, replace=True)
        raise RuntimeError(f"Run failed at {path}: {error}") from error
    summary = {
        "path": str(path), "acquisition": status["acquisition"],
        "reason": status.get("reason"), "batch_stop_reason": status["batch_stop_reason"],
        "levels": status["levels"], "captured_frames": status["captured_frames"],
    }
    announce(f"{path.name}: {summary['acquisition']}")
    return summary


def run_audio_command(args):
    from acoustics.capture import cancellation_signals
    from acoustics.devices import resolve_devices
    from acoustics.excitation import make_excitation
    from acoustics.storage import audio_lock, runtime_provenance
    from acoustics.volume import managed_volume, require_default_output

    config = load_config(args.config)
    if args.command == "check-levels":
        config = config.for_level_check()
    notes = args.notes.read_text(encoding="utf-8") if args.notes else None
    devices = resolve_devices(config.audio)
    plan = make_plan(args, config, devices)
    if args.dry_run:
        emit({"dry_run": True, "plan": plan}, args.json)
        return 0
    if args.volume is None:
        raise ValueError("Playback requires an explicit --volume; choose a conservative test level")
    announce(json.dumps(plan, indent=2))
    if not args.arm:
        if not sys.stdin.isatty():
            raise ValueError("Playback requires --arm in noninteractive mode; use --dry-run to inspect first")
        announce("Confirm comfortable system volume and a quiet room. Type ARM to play and record:")
        if sys.stdin.readline().strip() != "ARM":
            announce("Cancelled; no playback or recording.")
            return EXIT_CANCELLED
    runs = []
    exit_code = 0
    volume_report = None
    with audio_lock(), cancellation_signals() as cancelled:
        playback = make_excitation(config)
        provenance = runtime_provenance()
        announce(f"Test output volume: {args.volume}%; original volume/mute will be restored afterward.")
        wait_countdown(config.capture.countdown_seconds, cancelled)
        if not cancelled.is_set():
            volume_path = Path(plan["output_parent"]) / f"volume-{uuid4().hex}.json"
            plan["volume_control_file"] = str(volume_path)
            announce(f"Volume audit: {volume_path}")
            with managed_volume(args.volume, config.audio, volume_path) as volume_report:
                expected_volume = volume_report["test_snapshot"]
                for index in range(args.count):
                    if cancelled.is_set():
                        exit_code = EXIT_CANCELLED
                        break
                    require_default_output(config.audio)
                    announce(f"Capture {index + 1}/{args.count}")
                    summary = capture_run(
                        args, plan, config, devices, playback, notes, provenance, expected_volume, cancelled,
                    )
                    runs.append(summary)
                    if summary["acquisition"] != "complete" or summary["batch_stop_reason"]:
                        exit_code = EXIT_CANCELLED if summary["acquisition"] == "aborted" else EXIT_FAILURE
                        break
                    if index + 1 < args.count:
                        cancelled.wait(config.capture.gap_seconds)
            announce("Original output volume and mute state restored and verified.")
        if cancelled.is_set():
            exit_code = EXIT_CANCELLED
    emit({"plan": plan, "runs": runs, "volume": volume_report, "exit_code": exit_code}, args.json)
    return exit_code


def main():
    args = parser().parse_args()
    try:
        if args.command == "analyze":
            from acoustics.analysis import analyze_run

            emit(analyze_run(args.run, args.arrival_min_seconds, args.arrival_max_seconds), args.json)
            return 0
        if args.command == "validate-config":
            config = load_config(args.config)
            emit({"valid": True, "config": asdict(config), "device_support_checked": False}, args.json)
            return 0
        if args.command == "devices":
            from acoustics.devices import list_devices

            emit({"devices": list_devices()}, args.json)
            return 0
        return run_audio_command(args)
    except KeyboardInterrupt:
        announce("Cancelled.")
        return EXIT_CANCELLED
    except Exception as error:
        message = f"{type(error).__name__}: {error}"
        if args.json:
            emit({"error": message, "exit_code": EXIT_FAILURE}, True)
        else:
            announce(message)
        return EXIT_FAILURE
