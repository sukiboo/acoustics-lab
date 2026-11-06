from contextlib import ExitStack, redirect_stdout
from dataclasses import asdict, replace
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

import numpy as np
import soundfile as sf

from acoustics import analysis, cli, impulse, storage
from acoustics.config import load_config
from acoustics.constants import CAPTURE_INPUT_FILES, ESS_WAVEFORM_KIND, MAX_ANALYSIS_FFT_FRAMES
from acoustics.excitation import make_excitation

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "config" / "macbook.toml"
SWEEP_SECONDS = 0.1
PRE_SECONDS = 0.02
POST_SECONDS = 0.2
SEARCH_END_SECONDS = 0.15
DELAY_FRAMES = 137
GAIN = 0.5
REFLECTION_DELAY_FRAMES = 1703
REFLECTION_GAIN = -0.25
RANDOM_SEED = 904
NOISE_AMPLITUDE = 0.001
FFT_TOLERANCE = 5e-13
INVERSE_TOLERANCE = 5e-15
WAV_TOLERANCE = 1e-7
GAIN_TOLERANCE = 1e-6
SUBPROCESS_TIMEOUT_SECONDS = 30
BLOCKED_MODULES = ("sounddevice", "acoustics.capture", "acoustics.devices", "acoustics.volume")
OFFLINE_CLI_SCRIPT = """
import sys
sys.modules.update(dict.fromkeys(('sounddevice', 'acoustics.capture', 'acoustics.devices', 'acoustics.volume')))
from acoustics import storage

def forbidden(*args, **kwargs):
    raise AssertionError('Volume access forbidden in offline analysis')

storage.volume_snapshot = forbidden
from acoustics.cli import main
sys.argv = ['acoustics', 'analyze', sys.argv[1], '--arrival-max-seconds', sys.argv[2], '--json']
raise SystemExit(main())
"""


def forward_frequency_inverse(sweep, start_hz, end_hz):
    frequencies = start_hz * (end_hz / start_hz) ** (np.arange(len(sweep)) / len(sweep))
    weighted = sweep * frequencies
    return (weighted / np.sum(sweep * weighted))[::-1]


class ImpulseMathTests(unittest.TestCase):
    def test_fft_matches_direct_full_convolution_without_wraparound(self):
        rng = np.random.default_rng(RANDOM_SEED)
        for first_size, second_size in ((1, 1), (17, 23), (128, 63)):
            with self.subTest(lengths=(first_size, second_size)):
                first, second = rng.normal(size=first_size), rng.normal(size=second_size)
                result = impulse.linear_convolve(first, second)
                np.testing.assert_allclose(
                    result, np.convolve(first, second), rtol=FFT_TOLERANCE, atol=FFT_TOLERANCE,
                )
                self.assertEqual(len(result), first_size + second_size - 1)
                self.assertAlmostEqual(result[-1], first[-1] * second[-1], delta=FFT_TOLERANCE)

    def test_inverse_matches_independent_forward_frequency_weighting(self):
        sweep = np.array([0.0, 0.3, -0.2, 0.8, -0.7, 0.2, 0.0])
        start_hz, end_hz = 200.0, 8000.0
        actual, metadata = impulse.make_inverse(sweep, start_hz, end_hz)
        expected = forward_frequency_inverse(sweep, start_hz, end_hz)
        np.testing.assert_allclose(actual, expected, rtol=INVERSE_TOLERANCE, atol=INVERSE_TOLERANCE)
        self.assertAlmostEqual(np.convolve(sweep, actual)[len(sweep) - 1], 1, delta=INVERSE_TOLERANCE)
        self.assertFalse(np.allclose(actual, sweep[::-1] / np.dot(sweep, sweep)))
        self.assertEqual(metadata["reference_zero_frame"], len(sweep) - 1)

    def test_invalid_convolution_inputs_and_memory_bound(self):
        for first, second in (([], [1]), ([1], []), ([[1]], [1]), ([np.nan], [1]), ([1], [np.inf])):
            with self.subTest(first=first, second=second), self.assertRaises(ValueError):
                impulse.linear_convolve(first, second)
        with self.assertRaisesRegex(ValueError, "memory bound"):
            impulse.convolution_frames(MAX_ANALYSIS_FFT_FRAMES, 2)
        self.assertEqual(
            impulse.convolution_frames(MAX_ANALYSIS_FFT_FRAMES, 1),
            (MAX_ANALYSIS_FFT_FRAMES, MAX_ANALYSIS_FFT_FRAMES),
        )

    def test_invalid_inverse_inputs(self):
        for sweep, low, high in (
            ([], 200, 8000), ([1], 200, 8000), ([[1, 2]], 200, 8000),
            ([0, 0], 200, 8000), ([1, np.nan], 200, 8000),
            ([1, 2], 0, 8000), ([1, 2], 8000, 200), ([1, 2], 200, np.inf),
        ):
            with self.subTest(sweep=sweep, low=low, high=high), self.assertRaises(ValueError):
                impulse.make_inverse(sweep, low, high)


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.directory = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.stack.enter_context(patch.dict(sys.modules, dict.fromkeys(BLOCKED_MODULES)))
        self.stack.enter_context(patch.object(
            storage, "volume_snapshot", side_effect=AssertionError("Volume access forbidden"),
        ))
        self.stack.enter_context(patch.object(analysis, "runtime_provenance", return_value={"synthetic": True}))
        self.original = load_config(PROFILE)
        self.config = replace(
            self.original,
            sweep=replace(self.original.sweep, duration_seconds=SWEEP_SECONDS),
            capture=replace(
                self.original.capture, pre_seconds=PRE_SECONDS, post_seconds=POST_SECONDS,
                level_check_seconds=SWEEP_SECONDS,
            ),
        )

    def fixture(self, *, config=None, taps=((DELAY_FRAMES, GAIN),)):
        config = config or self.config
        run = storage.reserve_run(self.directory)
        excitation = make_excitation(config)
        recording = np.zeros(config.total_frames, dtype=np.float64)
        active = excitation[:, -1].astype(np.float64)
        for delay, gain in taps:
            if delay >= 0:
                recording[delay:] += gain * active[:len(active) - delay]
            else:
                recording[:delay] += gain * active[-delay:]
        storage.write_text(run / "acquisition-config.toml", config.to_toml())
        storage.write_wav(run / "excitation.wav", excitation, config.audio.sample_rate)
        storage.write_wav(run / "submitted-output.wav", excitation, config.audio.sample_rate)
        storage.write_wav(run / "recording.wav", recording, config.audio.sample_rate)
        storage.write_json(run / "metadata.json", {
            "schema_version": 1,
            "synthetic": True,
            "config": asdict(config),
            "waveform": {
                "kind": ESS_WAVEFORM_KIND, "phase_start_radians": 0,
                "sweep_start_frame": config.pre_frames, "sweep_frames": config.sweep_frames,
                "playback_channels": config.audio.output_channel,
                "active_channel_one_based": config.audio.output_channel,
                "excitation_file": "excitation.wav", "excitation_sha256": storage.sha256(run / "excitation.wav"),
            },
        })
        storage.write_json(run / "capture-status.json", {
            "schema_version": 1, "acquisition": "complete", "files_finalized": True,
            "callback_flags": [], "batch_stop_reason": None,
            "requested_frames": config.total_frames, "captured_frames": config.total_frames,
            "actual_stream_sample_rate": config.audio.sample_rate,
            "sha256": {name: storage.sha256(run / name) for name in CAPTURE_INPUT_FILES},
        })
        return run

    def read_json(self, path):
        return json.loads(path.read_text(encoding="utf-8"))

    def rehash(self, run):
        status = self.read_json(run / "capture-status.json")
        status["sha256"] = {name: storage.sha256(run / name) for name in CAPTURE_INPUT_FILES}
        storage.write_json(run / "capture-status.json", status, replace=True)

    def analyze(self, run, low=0.0, high=SEARCH_END_SECONDS):
        return Path(analysis.analyze_run(run, low, high)["path"])

    def test_known_integer_delay_gain_and_polarity_across_rates_and_durations(self):
        cases = ((44100, SWEEP_SECONDS, 0.25), (48000, SWEEP_SECONDS, 1.0),
                 (96000, SWEEP_SECONDS, -0.75), (48000, 1.0, 0.125),
                 (48000, self.original.sweep.duration_seconds, -0.375))
        for rate, duration, gain in cases:
            with self.subTest(rate=rate, duration=duration, gain=gain):
                config = replace(
                    self.config, audio=replace(self.config.audio, sample_rate=rate),
                    sweep=replace(self.config.sweep, duration_seconds=duration),
                )
                run = self.fixture(config=config, taps=((DELAY_FRAMES, gain),))
                output = self.analyze(run)
                metadata = self.read_json(output / "impulse-metadata.json")
                response, actual_rate = sf.read(output / "impulse-response.wav")
                expected_peak = config.pre_frames + config.sweep_frames - 1 + DELAY_FRAMES
                self.assertEqual(actual_rate, rate)
                self.assertEqual(metadata["candidate_peak_frame"], expected_peak)
                self.assertEqual(int(np.argmax(np.abs(response))), expected_peak)
                self.assertEqual(metadata["candidate_delay_seconds"], DELAY_FRAMES / rate)
                self.assertAlmostEqual(response[expected_peak], gain, delta=GAIN_TOLERANCE)
                self.assertEqual(len(response), config.total_frames + config.sweep_frames - 1)
                self.assertIsNone(metadata["decay_metrics"])

    def test_reflections_match_direct_convolution_and_preserve_crop_timing(self):
        run = self.fixture(taps=((DELAY_FRAMES, GAIN), (REFLECTION_DELAY_FRAMES, REFLECTION_GAIN)))
        output = self.analyze(run)
        excitation, rate = sf.read(run / "excitation.wav")
        recorded, _ = sf.read(run / "recording.wav")
        sweep = excitation[self.config.pre_frames:self.config.pre_frames + self.config.sweep_frames, -1]
        inverse = forward_frequency_inverse(sweep, self.config.sweep.start_hz, self.config.sweep.end_hz)
        expected = np.convolve(recorded, inverse)
        response, _ = sf.read(output / "impulse-response.wav")
        np.testing.assert_allclose(response, expected, rtol=WAV_TOLERANCE, atol=WAV_TOLERANCE)
        reference, _ = sf.read(output / "reference-response.wav")
        np.testing.assert_allclose(reference, np.convolve(sweep, inverse), rtol=WAV_TOLERANCE, atol=WAV_TOLERANCE)
        metadata = self.read_json(output / "impulse-metadata.json")
        crop = metadata["inspection_window"]
        start, end = crop["source_frames_half_open"]
        window, _ = sf.read(output / crop["file"])
        np.testing.assert_array_equal(window, response[start:end])
        self.assertEqual(start + crop["zero_delay_frame"], metadata["zero_delay_frame"])
        self.assertEqual(start + crop["candidate_peak_frame"], metadata["candidate_peak_frame"])
        self.assertEqual(end, self.config.total_frames)
        self.assertEqual(crop["seconds_after_candidate"], (end - 1 - metadata["candidate_peak_frame"]) / rate)
        self.assertEqual(metadata["full_overlap_frames_half_open"], [self.config.sweep_frames - 1, self.config.total_frames])
        ET.parse(output / "inspection.svg")

    def test_search_excludes_stronger_late_reflection(self):
        run = self.fixture(taps=((DELAY_FRAMES, GAIN), (REFLECTION_DELAY_FRAMES, 1.0)))
        high = (DELAY_FRAMES + REFLECTION_DELAY_FRAMES) / (2 * self.config.audio.sample_rate)
        output = self.analyze(run, high=high)
        metadata = self.read_json(output / "impulse-metadata.json")
        self.assertEqual(metadata["candidate_peak_frame"], metadata["zero_delay_frame"] + DELAY_FRAMES)
        response, _ = sf.read(output / "impulse-response.wav")
        self.assertEqual(int(np.argmax(np.abs(response))), metadata["zero_delay_frame"] + REFLECTION_DELAY_FRAMES)

    def test_negative_delay_and_search_boundary_are_preserved(self):
        run = self.fixture(taps=((-DELAY_FRAMES, GAIN),))
        output = self.analyze(run, low=-PRE_SECONDS, high=0.0)
        metadata = self.read_json(output / "impulse-metadata.json")
        self.assertEqual(metadata["candidate_delay_seconds"], -DELAY_FRAMES / self.config.audio.sample_rate)
        run = self.fixture(taps=((0, GAIN),))
        output = self.analyze(run)
        self.assertTrue(self.read_json(output / "diagnostics.json")["candidate_at_search_boundary"])

    def test_noise_only_never_becomes_a_reverberation_result(self):
        run = self.fixture()
        noise = np.random.default_rng(RANDOM_SEED).normal(scale=NOISE_AMPLITUDE, size=self.config.total_frames)
        sf.write(run / "recording.wav", noise, self.config.audio.sample_rate, subtype="FLOAT")
        self.rehash(run)
        output = self.analyze(run)
        self.assertIsNone(self.read_json(output / "impulse-metadata.json")["decay_metrics"])
        self.assertIn("unvalidated", self.read_json(output / "analysis-status.json")["acoustic_validity"])
        self.assertIn("not a validated direct arrival", self.read_json(output / "impulse-metadata.json")["candidate_note"])

    def test_repeat_analysis_preserves_source_and_previous_outputs(self):
        run = self.fixture()
        originals = {path.name: storage.sha256(path) for path in run.iterdir()}
        first = self.analyze(run)
        first_hashes = {path.name: storage.sha256(path) for path in first.iterdir()}
        second = self.analyze(run)
        self.assertNotEqual(first, second)
        for name, digest in originals.items():
            self.assertEqual(storage.sha256(run / name), digest)
        for name, digest in first_hashes.items():
            self.assertEqual(storage.sha256(first / name), digest)
        for output in (first, second):
            status = self.read_json(output / "analysis-status.json")
            self.assertEqual(status["state"], "complete")
            self.assertEqual(set(status["sha256"]), {path.name for path in output.iterdir()} - {"analysis-status.json"})
            for name, digest in status["sha256"].items():
                self.assertEqual(storage.sha256(output / name), digest)
            self.assertEqual(self.read_json(output / "provenance.json")["source_sha256"], originals)

    def test_unfinalized_failed_or_flagged_captures_are_rejected(self):
        for key, value in (
            ("files_finalized", False), ("acquisition", "aborted"), ("acquisition", "failed"),
            ("callback_flags", ["input overflow"]), ("batch_stop_reason", "volume changed"),
            ("schema_version", 999), ("captured_frames", 0), ("actual_stream_sample_rate", 12345),
        ):
            with self.subTest(key=key, value=value):
                run = self.fixture()
                status = self.read_json(run / "capture-status.json")
                status[key] = value
                storage.write_json(run / "capture-status.json", status, replace=True)
                with self.assertRaises(ValueError):
                    self.analyze(run)
                self.assertFalse((run / "analysis").exists())

    def test_missing_and_tampered_files_are_rejected(self):
        run = self.fixture()
        with (run / "recording.wav").open("ab") as stream:
            stream.write(b"tampered")
        with self.assertRaisesRegex(ValueError, "hash: recording.wav"):
            self.analyze(run)
        (run / "recording.wav").unlink()
        with self.assertRaises(FileNotFoundError):
            self.analyze(run)

    def test_rehashed_invalid_audio_is_rejected(self):
        for problem in ("truncated", "rate", "channels", "format", "nonfinite", "silent", "clipped"):
            with self.subTest(problem=problem):
                run = self.fixture()
                data, rate = sf.read(run / "recording.wav")
                subtype = "FLOAT"
                if problem == "truncated":
                    data = data[:-1]
                elif problem == "rate":
                    rate //= 2
                elif problem == "channels":
                    data = np.column_stack((data, data))
                elif problem == "format":
                    subtype = "PCM_16"
                elif problem == "nonfinite":
                    data[-1] = np.nan
                elif problem == "silent":
                    data[:] = 0
                elif problem == "clipped":
                    data[-1] = self.config.safety.clip_threshold
                sf.write(run / "recording.wav", data, rate, subtype=subtype)
                self.rehash(run)
                with self.assertRaises(ValueError):
                    self.analyze(run)

    def test_submitted_output_and_waveform_metadata_must_match(self):
        for problem in ("submitted", "metadata", "unused-channel", "pre-sweep"):
            with self.subTest(problem=problem):
                run = self.fixture()
                metadata = self.read_json(run / "metadata.json")
                data, rate = sf.read(run / "excitation.wav")
                if problem == "metadata":
                    metadata["waveform"]["sweep_start_frame"] += 1
                elif problem == "submitted":
                    sf.write(run / "submitted-output.wav", np.zeros_like(data), rate, subtype="FLOAT")
                else:
                    frame = self.config.pre_frames if problem == "unused-channel" else 0
                    data[frame, 0 if problem == "unused-channel" else -1] = GAIN
                    for name in ("excitation.wav", "submitted-output.wav"):
                        sf.write(run / name, data, rate, subtype="FLOAT")
                    metadata["waveform"]["excitation_sha256"] = storage.sha256(run / "excitation.wav")
                storage.write_json(run / "metadata.json", metadata, replace=True)
                self.rehash(run)
                with self.assertRaises(ValueError):
                    self.analyze(run)

    def test_invalid_search_bounds_create_no_analysis(self):
        run = self.fixture()
        for low, high in ((0, 0), (1, 0), (np.nan, 1), (0, np.inf), (-1, 0), (0, 1)):
            with self.subTest(low=low, high=high), self.assertRaises(ValueError):
                self.analyze(run, low=low, high=high)
        self.assertFalse((run / "analysis").exists())

    def test_storage_failure_and_cancellation_leave_failed_analysis(self):
        for error in (OSError("simulated disk full"), KeyboardInterrupt()):
            with self.subTest(error=type(error).__name__):
                run = self.fixture()
                originals = {path.name: storage.sha256(path) for path in run.iterdir()}
                with patch.object(analysis, "write_wav", side_effect=error):
                    with self.assertRaises(type(error)):
                        self.analyze(run)
                status = self.read_json(next((run / "analysis").glob("*/analysis-status.json")))
                self.assertEqual(status["state"], "failed")
                self.assertIn(type(error).__name__, status["reason"])
                for name, digest in originals.items():
                    self.assertEqual(storage.sha256(run / name), digest)

    def test_source_mutation_during_analysis_is_detected(self):
        run = self.fixture()
        original_write = analysis.write_text

        def mutate_after_report(path, text):
            original_write(path, text)
            if path.name == "report.md":
                with (run / "recording.wav").open("ab") as stream:
                    stream.write(b"changed during processing")

        with patch.object(analysis, "write_text", side_effect=mutate_after_report):
            with self.assertRaisesRegex(ValueError, "Source changed during analysis"):
                self.analyze(run)
        status = self.read_json(next((run / "analysis").glob("*/analysis-status.json")))
        self.assertEqual(status["state"], "failed")

    def test_cli_runs_in_fresh_process_with_audio_imports_and_volume_queries_blocked(self):
        run = self.fixture()
        result = subprocess.run(
            [sys.executable, "-c", OFFLINE_CLI_SCRIPT, str(run), str(SEARCH_END_SECONDS)],
            cwd=ROOT, capture_output=True, text=True, timeout=SUBPROCESS_TIMEOUT_SECONDS,
        )
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        summary = json.loads(result.stdout)
        self.assertEqual(summary["state"], "complete")
        self.assertIsNone(summary["decay_metrics"])

    def test_cli_invalid_capture_returns_failure_json(self):
        run = self.fixture()
        status = self.read_json(run / "capture-status.json")
        status["acquisition"] = "aborted"
        storage.write_json(run / "capture-status.json", status, replace=True)
        with patch.object(sys, "argv", ["acoustics", "analyze", str(run), "--json"]):
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(cli.main(), 1)
        self.assertIn("complete, finalized", json.loads(output.getvalue())["error"])


if __name__ == "__main__":
    unittest.main()
