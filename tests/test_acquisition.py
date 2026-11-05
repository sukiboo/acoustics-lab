from contextlib import ExitStack, redirect_stderr, redirect_stdout
from dataclasses import replace
import io
import itertools
import json
from pathlib import Path
import signal
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import sounddevice as sd
import soundfile as sf

from acoustics import capture, cli, devices, storage, volume
from acoustics.config import load_config, validate
from acoustics.constants import BLOCK_SIZE, CANCEL_FADE_SECONDS, DTYPE
from acoustics.excitation import make_excitation

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "config" / "macbook.toml"
SHORT_SWEEP_SECONDS = 0.1
SHORT_SILENCE_SECONDS = 0.02
INPUT_AMPLITUDE = 0.125
FLOAT32_TOLERANCE = 1e-7
FAKE_VOLUME = {
    "source": "test fixture",
    "value": "output volume:25, input volume:50, output muted:false",
}
FAKE_LATENCY = (0.01, 0.02)
FAKE_CLOCK_STEP = 100.0
FAKE_CANCELLATION_CLOCK_STEP = 0.5
FAKE_INPUT_INDEX = 17
FAKE_OUTPUT_INDEX = 29


class FakeStream:
    def __init__(self, config, cancelled, *, mode="complete", **kwargs):
        self.config = config
        self.cancelled = cancelled
        self.mode = mode
        self.kwargs = kwargs
        self.samplerate = kwargs["samplerate"]
        self.latency = FAKE_LATENCY
        self.active = False
        self.started = False
        self.closed = False
        self.aborted = False
        self.outputs = []

    def start(self):
        self.started = True
        if self.mode == "start-error":
            raise RuntimeError("simulated start failure")
        self.active = self.mode != "inactive"
        if self.mode == "stall-cancel":
            self.cancelled.set()
        if self.mode in ("stall", "stall-cancel", "inactive"):
            return
        for block in range(self.config.total_frames // BLOCK_SIZE):
            incoming = np.full(
                (BLOCK_SIZE, self.config.audio.input_channel),
                INPUT_AMPLITUDE, dtype=DTYPE,
            )
            outgoing = np.full(
                (BLOCK_SIZE, self.config.audio.output_channel), np.nan, dtype=DTYPE,
            )
            status = sd.CallbackFlags()
            if self.mode == "clip":
                incoming[0, -1] = 1
            elif self.mode == "nonfinite":
                incoming[0, -1] = np.nan
            elif self.mode == "silent":
                incoming.fill(0)
            elif self.mode == "overflow":
                status = sd.CallbackFlags(2)
            elif self.mode == "select-channel":
                incoming[:, 0] = np.nan
            elif self.mode == "cancel" and block == 1:
                self.cancelled.set()
            timing = SimpleNamespace(
                inputBufferAdcTime=block * BLOCK_SIZE / self.samplerate,
                currentTime=block * BLOCK_SIZE / self.samplerate,
                outputBufferDacTime=block * BLOCK_SIZE / self.samplerate,
            )
            try:
                self.kwargs["callback"](incoming, outgoing, BLOCK_SIZE, timing, status)
            except (sd.CallbackStop, sd.CallbackAbort):
                self.outputs.append(outgoing.copy())
                self.active = False
                self.kwargs["finished_callback"]()
                return
            self.outputs.append(outgoing.copy())
        raise AssertionError("Capture did not stop at its frame boundary")

    def abort(self):
        self.aborted = True
        self.active = False
        self.kwargs["finished_callback"]()

    def close(self):
        self.closed = True
        self.active = False


class OfflineCase(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.directory = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.original = load_config(PROFILE)
        self.config = replace(
            self.original,
            sweep=replace(self.original.sweep, duration_seconds=SHORT_SWEEP_SECONDS),
            capture=replace(
                self.original.capture,
                pre_seconds=SHORT_SILENCE_SECONDS,
                post_seconds=SHORT_SILENCE_SECONDS,
                level_check_seconds=SHORT_SWEEP_SECONDS,
                countdown_seconds=0,
                gap_seconds=0,
            ),
        )
        self.cancelled = threading.Event()
        self.inventory = [
            {
                "index": FAKE_INPUT_INDEX,
                "hostapi": 0,
                "name": self.config.audio.input_device,
                "host_api_name": self.config.audio.host_api,
                "max_input_channels": 2,
                "max_output_channels": 0,
            },
            {
                "index": FAKE_OUTPUT_INDEX,
                "hostapi": 0,
                "name": self.config.audio.output_device,
                "host_api_name": self.config.audio.host_api,
                "max_input_channels": 0,
                "max_output_channels": 2,
            },
        ]
        self.pair = devices.DevicePair(*self.inventory)
        for name in ("Stream", "InputStream", "OutputStream", "RawStream", "play", "rec", "playrec"):
            self.stack.enter_context(patch.object(
                sd, name, side_effect=AssertionError("Real audio forbidden in offline tests"),
            ))
        self.stack.enter_context(patch.object(devices, "list_devices", return_value=self.inventory))
        self.stack.enter_context(patch.object(sd, "check_input_settings"))
        self.stack.enter_context(patch.object(sd, "check_output_settings"))
        self.stack.enter_context(patch.object(sd, "query_devices", return_value=self.inventory[1]))
        self.stack.enter_context(patch.object(sd, "query_hostapis", return_value={"name": self.config.audio.host_api}))
        self.volume_setter = self.stack.enter_context(patch.object(volume, "set_output_state"))
        self.stack.enter_context(patch.object(storage, "LOCK_PATH", self.directory / "audio.lock"))
        self.stack.enter_context(patch.object(storage, "volume_snapshot", return_value=FAKE_VOLUME))
        self.stack.enter_context(patch.object(storage, "runtime_provenance", return_value={"fixture": True}))
        self.stack.enter_context(redirect_stderr(io.StringIO()))
        self.stdout = self.stack.enter_context(redirect_stdout(io.StringIO()))
        self.profile = self.directory / "profile.toml"
        storage.write_text(self.profile, self.config.to_toml())

    def install_fake(self, mode="complete", *, cancel_on_open=False):
        self.streams = []

        def factory(**kwargs):
            stream = FakeStream(self.config, self.cancelled, mode=mode, **kwargs)
            self.streams.append(stream)
            if cancel_on_open:
                self.cancelled.set()
            return stream

        self.stack.enter_context(patch.object(sd, "Stream", side_effect=factory))

    def record(self):
        return capture.record(self.config, self.pair, make_excitation(self.config), self.cancelled)

    def arguments(self, *extra):
        return cli.parser().parse_args([
            "capture", "--config", str(self.profile), "--output", str(self.directory / "runs"),
            "--volume", "25",
            "--session", "pilot", "--room", "R1", "--position", "P1", "--condition", "A1",
            *extra,
        ])

    def run_capture_file(self):
        args = self.arguments("--arm")
        return cli.capture_run(
            args, cli.make_plan(args, self.config, self.pair), self.config, self.pair,
            make_excitation(self.config), "Operator and geometry notes", {},
            FAKE_VOLUME, self.cancelled,
        )


class ConfigAndWaveformTests(OfflineCase):
    def test_profile_round_trip_and_level_check(self):
        self.assertEqual(load_config(self.profile), self.config)
        shorter = self.original.for_level_check()
        self.assertEqual(shorter.sweep.duration_seconds, self.original.capture.level_check_seconds)
        self.assertEqual(shorter.sweep.peak_dbfs, self.original.sweep.peak_dbfs)
        self.assertEqual(shorter.total_frames % BLOCK_SIZE, 0)

    def test_invalid_profile_values_are_rejected(self):
        cases = (
            ("sample_rate = 48000", "sample_rate = true"),
            ("peak_dbfs = -18.0", "peak_dbfs = nan"),
            ("peak_dbfs = -18.0", "peak_dbfs = 0.0"),
            ("end_hz = 8000.0", "end_hz = 24000.0"),
            ("input_channel = 1", "input_channel = 0"),
            ("pre_seconds = 0.02", "pre_seconds = -1.0"),
            ("gap_seconds = 0", "gap_seconds = 61"),
            ("fade_seconds = 0.02", "fade_seconds = 0.1"),
            ("clip_threshold = 0.99", "clip_threshold = 0.5"),
            ("host_api =", "unknown_key ="),
        )
        text = self.config.to_toml()
        for old, new in cases:
            with self.subTest(value=new):
                self.assertIn(old, text)
                self.profile.write_text(text.replace(old, new), encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_config(self.profile)

    def test_duration_and_memory_limits(self):
        with self.assertRaisesRegex(ValueError, "duration"):
            validate(replace(self.config, capture=replace(self.config.capture, post_seconds=61)))
        large = replace(
            self.config,
            audio=replace(self.config.audio, sample_rate=96000, output_channel=8),
            sweep=replace(self.config.sweep, duration_seconds=30),
        )
        with self.assertRaisesRegex(ValueError, "buffers"):
            validate(large)

    def test_waveform_is_deterministic_bounded_and_channel_isolated(self):
        waveform = make_excitation(self.original)
        np.testing.assert_array_equal(waveform, make_excitation(self.original))
        self.assertEqual(waveform.dtype, np.dtype(DTYPE))
        self.assertEqual(waveform.shape, (self.original.total_frames, 2))
        self.assertTrue(np.isfinite(waveform).all())
        self.assertFalse(waveform[:, 0].any())
        self.assertFalse(waveform[:self.original.pre_frames].any())
        end = self.original.pre_frames + self.original.sweep_frames
        self.assertFalse(waveform[end:].any())
        self.assertAlmostEqual(
            float(np.max(np.abs(waveform))), 10 ** (self.original.sweep.peak_dbfs / 20),
            delta=FLOAT32_TOLERANCE,
        )
        self.assertEqual(waveform[self.original.pre_frames, -1], 0)
        self.assertEqual(waveform[end - 1, -1], 0)

    def test_sweep_frequency_increases_on_the_logarithmic_schedule(self):
        waveform = make_excitation(self.original)
        sweep = waveform[
            self.original.pre_frames:self.original.pre_frames + self.original.sweep_frames, -1
        ]
        crossings = np.flatnonzero((sweep[:-1] < 0) & (sweep[1:] >= 0))
        crossing_times = (
            crossings - sweep[crossings] / (sweep[crossings + 1] - sweep[crossings])
        ) / self.original.audio.sample_rate
        periods = np.diff(crossing_times)
        midpoint = (crossing_times[:-1] + crossing_times[1:]) / 2
        expected = self.original.sweep.start_hz * (
            self.original.sweep.end_hz / self.original.sweep.start_hz
        ) ** (midpoint / self.original.sweep.duration_seconds)
        np.testing.assert_allclose(1 / periods, expected, rtol=0.02)


class StorageTests(OfflineCase):
    def test_float_wav_round_trip_including_empty_audio(self):
        for name, audio in (
            ("stereo", make_excitation(self.config)),
            ("mono", np.array([0, INPUT_AMPLITUDE, -INPUT_AMPLITUDE], dtype=DTYPE)),
            ("empty", np.empty(0, dtype=DTYPE)),
        ):
            with self.subTest(name=name):
                path = self.directory / f"{name}.wav"
                storage.write_wav(path, audio, self.config.audio.sample_rate)
                actual, rate = sf.read(path, dtype=DTYPE)
                np.testing.assert_array_equal(actual, audio)
                self.assertEqual(rate, self.config.audio.sample_rate)
                self.assertEqual(sf.info(path).subtype, "FLOAT")
                before = storage.sha256(path)
                with self.assertRaises(FileExistsError):
                    storage.write_wav(path, audio, rate)
                self.assertEqual(storage.sha256(path), before)

    def test_atomic_failure_leaves_no_partial_final_file(self):
        path = self.directory / "broken.json"
        with self.assertRaisesRegex(RuntimeError, "injected"):
            with storage.atomic_file(path) as stream:
                stream.write(b"partial")
                raise RuntimeError("injected write failure")
        self.assertFalse(path.exists())
        self.assertEqual(list(self.directory.glob(".broken.json.*")), [])

    def test_run_numbering_and_json_replacement(self):
        self.assertEqual(storage.reserve_run(self.directory).name, "run-001")
        self.assertEqual(storage.reserve_run(self.directory).name, "run-002")
        path = self.directory / "status.json"
        storage.write_json(path, {"state": "recording"})
        with self.assertRaises(FileExistsError):
            storage.write_json(path, {"state": "complete"})
        storage.write_json(path, {"state": "complete"}, replace=True)
        self.assertEqual(json.loads(path.read_text()), {"state": "complete"})

    def test_audio_lock_is_exclusive_and_released(self):
        with storage.audio_lock():
            with self.assertRaisesRegex(RuntimeError, "Another acoustics process"):
                with storage.audio_lock():
                    self.fail("Second audio lock acquired")
        with storage.audio_lock():
            pass


class CaptureTests(OfflineCase):
    def test_complete_capture_preserves_samples_and_output(self):
        self.install_fake()
        result = self.record()
        self.assertEqual(result.status["acquisition"], "complete")
        self.assertEqual(result.status["captured_frames"], self.config.total_frames)
        np.testing.assert_array_equal(result.recording, INPUT_AMPLITUDE)
        np.testing.assert_array_equal(result.submitted_output, make_excitation(self.config))
        self.assertEqual(len(result.status["callback_times"]), self.config.total_frames // BLOCK_SIZE)
        self.assertTrue(self.streams[0].closed)
        json.dumps(result.status, allow_nan=False)

    def test_selected_input_channel_only(self):
        self.config = replace(self.config, audio=replace(self.config.audio, input_channel=2))
        self.install_fake("select-channel")
        result = self.record()
        self.assertEqual(result.status["acquisition"], "complete")
        np.testing.assert_array_equal(result.recording, INPUT_AMPLITUDE)

    def test_corruption_and_clipping_stop_and_preserve_prefix(self):
        for mode, reason in (("clip", "clipping"), ("nonfinite", "Nonfinite"), ("overflow", "callback status")):
            with self.subTest(mode=mode):
                self.install_fake(mode)
                result = self.record()
                self.assertEqual(result.status["acquisition"], "failed")
                self.assertIn(reason, result.status["reason"])
                self.assertEqual(len(result.recording), BLOCK_SIZE)
                self.assertFalse(result.submitted_output.any())
                self.assertTrue(self.streams[0].closed)
                json.dumps(result.status, allow_nan=False)

    def test_digital_silence_is_not_a_successful_capture(self):
        self.install_fake("silent")
        result = self.record()
        self.assertEqual(result.status["acquisition"], "failed")
        self.assertIn("digital silence", result.status["reason"])
        self.assertIsNone(result.status["levels"]["peak_dbfs"])

    def test_cancel_before_open_never_opens_stream(self):
        self.cancelled.set()
        result = self.record()
        self.assertEqual(result.status["acquisition"], "aborted")
        self.assertEqual(len(result.recording), 0)
        sd.Stream.assert_not_called()

    def test_cancel_during_device_open_does_not_start_stream(self):
        self.install_fake(cancel_on_open=True)
        result = self.record()
        self.assertEqual(result.status["acquisition"], "aborted")
        self.assertFalse(self.streams[0].started)
        self.assertTrue(self.streams[0].closed)
        self.assertEqual(len(result.recording), 0)

    def test_cancel_during_sweep_fades_and_saves_prefix(self):
        self.install_fake("cancel")
        result = self.record()
        self.assertEqual(result.status["acquisition"], "aborted")
        self.assertEqual(len(result.recording), 2 * BLOCK_SIZE)
        expected = make_excitation(self.config)[:2 * BLOCK_SIZE].copy()
        fade = round(CANCEL_FADE_SECONDS * self.config.audio.sample_rate)
        expected[BLOCK_SIZE:BLOCK_SIZE + fade] *= np.linspace(1, 0, fade, dtype=DTYPE)[:, None]
        expected[BLOCK_SIZE + fade:] = 0
        np.testing.assert_array_equal(result.submitted_output, expected)
        self.assertTrue(self.streams[0].closed)

    def test_open_failure_returns_failed_result(self):
        with patch.object(sd, "Stream", side_effect=sd.PortAudioError("simulated open failure")):
            result = self.record()
        self.assertEqual(result.status["acquisition"], "failed")
        self.assertIn("simulated open failure", result.status["reason"])
        self.assertEqual(len(result.recording), 0)

    def test_start_failure_closes_stream(self):
        self.install_fake("start-error")
        result = self.record()
        self.assertEqual(result.status["acquisition"], "failed")
        self.assertIn("simulated start failure", result.status["reason"])
        self.assertTrue(self.streams[0].closed)

    def test_stalled_and_inactive_streams_fail(self):
        for mode in ("stall", "inactive"):
            with self.subTest(mode=mode):
                self.install_fake(mode)
                with patch.object(capture.time, "monotonic", side_effect=itertools.count(0, FAKE_CLOCK_STEP)):
                    result = self.record()
                self.assertEqual(result.status["acquisition"], "failed")
                self.assertTrue(self.streams[0].closed)
                if mode == "stall":
                    self.assertTrue(self.streams[0].aborted)

    def test_stalled_stream_is_aborted_after_cancellation_timeout(self):
        self.install_fake("stall-cancel")
        with patch.object(
            capture.time, "monotonic",
            side_effect=itertools.count(0, FAKE_CANCELLATION_CLOCK_STEP),
        ):
            result = self.record()
        self.assertEqual(result.status["acquisition"], "aborted")
        self.assertIn("Cancellation timeout", result.status["reason"])
        self.assertTrue(self.streams[0].aborted)
        self.assertTrue(self.streams[0].closed)

    def test_unexpected_sample_rate_prevents_stream_start(self):
        stream = FakeStream(
            self.config, self.cancelled, samplerate=self.config.audio.sample_rate / 2,
        )
        with patch.object(sd, "Stream", return_value=stream):
            result = self.record()
        self.assertEqual(result.status["acquisition"], "failed")
        self.assertIn("Unexpected stream sample rate", result.status["reason"])
        self.assertFalse(stream.started)
        self.assertTrue(stream.closed)

    def test_signal_handlers_request_cancellation_and_are_restored(self):
        originals = {number: signal.getsignal(number) for number in (signal.SIGINT, signal.SIGTERM)}
        with capture.cancellation_signals() as cancelled:
            signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)
            self.assertTrue(cancelled.is_set())
        for number, original in originals.items():
            self.assertEqual(signal.getsignal(number), original)


class DeviceAndCliTests(OfflineCase):
    def test_exact_device_resolution_and_format_arguments(self):
        self.assertEqual(devices.resolve_devices(self.config.audio), self.pair)
        sd.check_output_settings.assert_called_once_with(
            device=FAKE_OUTPUT_INDEX, channels=2, dtype=DTYPE,
            samplerate=self.config.audio.sample_rate,
        )

    def test_missing_duplicate_and_insufficient_channel_devices_fail(self):
        with self.assertRaisesRegex(ValueError, "found 0"):
            devices.resolve_devices(replace(self.config.audio, input_device="not a device"))
        with patch.object(devices, "list_devices", return_value=[*self.inventory, self.inventory[0]]):
            with self.assertRaisesRegex(ValueError, "found 2"):
                devices.resolve_devices(self.config.audio)
        with self.assertRaisesRegex(ValueError, "channel 3"):
            devices.resolve_devices(replace(self.config.audio, output_channel=3))

    def test_dry_run_opens_no_stream_and_creates_no_capture_directory(self):
        args = self.arguments("--dry-run", "--json")
        self.assertEqual(cli.run_audio_command(args), 0)
        sd.Stream.assert_not_called()
        self.assertFalse(args.output.exists())
        self.assertTrue(json.loads(self.stdout.getvalue())["dry_run"])

    def test_noninteractive_capture_requires_arm(self):
        with patch.object(cli.sys.stdin, "isatty", return_value=False):
            with self.assertRaisesRegex(ValueError, "requires --arm"):
                cli.run_audio_command(self.arguments())
        sd.Stream.assert_not_called()

    def test_invalid_labels_and_counts_rejected(self):
        for extra in (("--count", "0"), ("--count", "11"), ("--session", "../escape")):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                cli.make_plan(self.arguments(*extra), self.config, self.pair)

    def test_capture_files_and_hashes_match_including_notes(self):
        self.install_fake()
        summary = self.run_capture_file()
        path = Path(summary["path"])
        status = json.loads((path / "capture-status.json").read_text())
        self.assertEqual(summary["acquisition"], "complete")
        self.assertTrue(status["files_finalized"])
        self.assertEqual(load_config(path / "acquisition-config.toml"), self.config)
        for name, digest in status["sha256"].items():
            self.assertEqual(storage.sha256(path / name), digest)
        self.assertEqual((path / "room-notes.md").read_text(), "Operator and geometry notes")

    def test_failed_capture_still_saves_partial_audio_and_status(self):
        self.install_fake("clip")
        summary = self.run_capture_file()
        path = Path(summary["path"])
        status = json.loads((path / "capture-status.json").read_text())
        self.assertEqual(summary["acquisition"], "failed")
        self.assertTrue(status["files_finalized"])
        self.assertEqual(sf.info(path / "recording.wav").frames, BLOCK_SIZE)

    def test_batch_stops_after_first_failed_capture(self):
        self.install_fake("clip")
        self.assertEqual(cli.run_audio_command(self.arguments("--arm", "--json")), 1)
        self.assertEqual(len(self.streams), 1)
        self.assertEqual(len(json.loads(self.stdout.getvalue())["runs"]), 1)

    def test_successful_batch_keeps_three_separate_recordings(self):
        self.install_fake()
        self.assertEqual(cli.run_audio_command(self.arguments("--arm", "--json")), 0)
        runs = json.loads(self.stdout.getvalue())["runs"]
        self.assertEqual(len(runs), 3)
        self.assertEqual(len({run["path"] for run in runs}), 3)
        self.assertEqual(len(self.streams), 3)
        for run in runs:
            self.assertEqual(run["acquisition"], "complete")
            self.assertTrue((Path(run["path"]) / "recording.wav").exists())

    def test_volume_change_during_capture_stops_the_batch(self):
        self.install_fake()
        changed = {**FAKE_VOLUME, "value": "output volume:100, input volume:50"}
        with patch.object(
            storage, "volume_snapshot",
            side_effect=[FAKE_VOLUME, FAKE_VOLUME, FAKE_VOLUME, changed, FAKE_VOLUME],
        ):
            self.assertEqual(cli.run_audio_command(self.arguments("--arm", "--json")), 1)
        runs = json.loads(self.stdout.getvalue())["runs"]
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["acquisition"], "complete")
        self.assertIn("changed during capture", runs[0]["batch_stop_reason"])

    def test_volume_change_blocks_playback(self):
        changed = {**FAKE_VOLUME, "value": "output volume:100, input volume:50"}
        with patch.object(storage, "volume_snapshot", return_value=changed):
            with self.assertRaisesRegex(RuntimeError, "settings changed"):
                self.run_capture_file()
        sd.Stream.assert_not_called()

    def test_storage_failure_is_reported_and_stops_before_audio(self):
        with patch.object(storage, "write_wav", side_effect=OSError("simulated disk full")):
            with self.assertRaisesRegex(RuntimeError, "simulated disk full"):
                self.run_capture_file()
        sd.Stream.assert_not_called()
        path = next((self.directory / "runs").rglob("capture-status.json"))
        status = json.loads(path.read_text())
        self.assertEqual(status["acquisition"], "failed")
        self.assertFalse(status["files_finalized"])


class VolumeTests(OfflineCase):
    def test_successful_batch_restores_and_records_original_state(self):
        self.install_fake()
        self.assertEqual(cli.run_audio_command(self.arguments("--arm", "--json")), 0)
        result = json.loads(self.stdout.getvalue())
        self.assertTrue(result["volume"]["restoration_verified"])
        audit = json.loads(Path(result["plan"]["volume_control_file"]).read_text())
        self.assertEqual(audit, result["volume"])
        self.assertEqual(audit["original"], {"volume": 25, "muted": False})
        self.assertEqual(self.volume_setter.call_count, 2)
        self.volume_setter.assert_called_with(volume=25, muted=False)
        for run in result["runs"]:
            metadata = json.loads((Path(run["path"]) / "metadata.json").read_text())
            self.assertEqual(metadata["volume_control_file"], result["plan"]["volume_control_file"])

    def test_original_muted_state_is_restored_after_capture_exception(self):
        original = {**FAKE_VOLUME, "value": "output volume:0, input volume:50, output muted:true"}
        path = self.directory / "volume.json"
        with patch.object(storage, "volume_snapshot", side_effect=[original, FAKE_VOLUME, original]):
            with self.assertRaisesRegex(RuntimeError, "capture failed"):
                with volume.managed_volume(25, self.config.audio, path):
                    raise RuntimeError("capture failed")
        self.assertEqual(self.volume_setter.call_args_list[0].kwargs, {"volume": 25, "muted": False})
        self.volume_setter.assert_called_with(volume=0, muted=True)
        audit = json.loads(path.read_text())
        self.assertTrue(audit["restoration_verified"])
        self.assertIn("capture failed", audit["operation_error"])

    def test_cancellation_restores_original_volume(self):
        path = self.directory / "volume.json"
        with self.assertRaises(KeyboardInterrupt):
            with volume.managed_volume(25, self.config.audio, path):
                raise KeyboardInterrupt
        self.volume_setter.assert_called_with(volume=25, muted=False)
        self.assertTrue(json.loads(path.read_text())["restoration_verified"])

    def test_partial_apply_failure_still_restores(self):
        self.volume_setter.side_effect = [RuntimeError("partial apply"), None]
        path = self.directory / "volume.json"
        with self.assertRaisesRegex(RuntimeError, "partial apply"):
            with volume.managed_volume(25, self.config.audio, path):
                self.fail("Capture should not begin")
        self.assertEqual(self.volume_setter.call_count, 2)
        self.assertTrue(json.loads(path.read_text())["restoration_verified"])

    def test_apply_verification_failure_prevents_capture_and_restores(self):
        wrong = {**FAKE_VOLUME, "value": "output volume:40, input volume:50, output muted:false"}
        path = self.directory / "volume.json"
        with patch.object(storage, "volume_snapshot", side_effect=[FAKE_VOLUME, wrong, FAKE_VOLUME]):
            with self.assertRaisesRegex(RuntimeError, "verification failed"):
                with volume.managed_volume(25, self.config.audio, path):
                    self.fail("Capture should not begin")
        self.assertTrue(json.loads(path.read_text())["restoration_verified"])

    def test_unreadable_original_prevents_all_volume_changes(self):
        with patch.object(storage, "volume_snapshot", return_value={"source": "unavailable"}):
            with self.assertRaisesRegex(RuntimeError, "Cannot read original"):
                with volume.managed_volume(25, self.config.audio, self.directory / "volume.json"):
                    self.fail("Capture should not begin")
        self.volume_setter.assert_not_called()

    def test_wrong_default_output_prevents_volume_changes(self):
        wrong = {**self.inventory[1], "name": "Other speakers"}
        with patch.object(sd, "query_devices", return_value=wrong):
            with self.assertRaisesRegex(RuntimeError, "default output does not match"):
                with volume.managed_volume(25, self.config.audio, self.directory / "volume.json"):
                    self.fail("Capture should not begin")
        self.volume_setter.assert_not_called()

    def test_restoration_failure_is_reported_and_persisted(self):
        self.volume_setter.side_effect = [None, RuntimeError("restore denied")]
        path = self.directory / "volume.json"
        with self.assertRaisesRegex(RuntimeError, "cleanup requires attention"):
            with volume.managed_volume(25, self.config.audio, path):
                pass
        audit = json.loads(path.read_text())
        self.assertFalse(audit["restoration_verified"])
        self.assertIn("restore denied", audit["cleanup_errors"][0])

    def test_restore_verification_mismatch_is_a_failure(self):
        wrong = {**FAKE_VOLUME, "value": "output volume:40, input volume:50, output muted:false"}
        path = self.directory / "volume.json"
        with patch.object(storage, "volume_snapshot", side_effect=[FAKE_VOLUME, FAKE_VOLUME, wrong]):
            with self.assertRaisesRegex(RuntimeError, "does not match the original"):
                with volume.managed_volume(25, self.config.audio, path):
                    pass
        self.assertFalse(json.loads(path.read_text())["restoration_verified"])

    def test_storage_failure_after_setting_volume_still_restores(self):
        path = self.directory / "volume.json"
        with patch.object(storage, "write_json", side_effect=[None, OSError("disk full"), None]):
            with self.assertRaisesRegex(OSError, "disk full"):
                with volume.managed_volume(25, self.config.audio, path):
                    self.fail("Capture should not begin")
        self.assertEqual(self.volume_setter.call_count, 2)
        self.volume_setter.assert_called_with(volume=25, muted=False)

    def test_dry_run_never_changes_volume(self):
        self.assertEqual(cli.run_audio_command(self.arguments("--dry-run")), 0)
        self.volume_setter.assert_not_called()

    def test_missing_or_invalid_test_volume_never_changes_volume(self):
        args = self.arguments("--arm")
        args.volume = None
        with self.assertRaisesRegex(ValueError, "explicit --volume"):
            cli.run_audio_command(args)
        for value in (0, 101):
            args.volume = value
            with self.assertRaisesRegex(ValueError, "--volume must"):
                cli.run_audio_command(args)
        self.volume_setter.assert_not_called()
        sd.Stream.assert_not_called()


if __name__ == "__main__":
    unittest.main()
