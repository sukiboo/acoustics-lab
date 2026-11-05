from contextlib import closing, contextmanager
from dataclasses import dataclass
import signal
import threading
import time

import numpy as np
import sounddevice as sd

from acoustics.config import Config
from acoustics.constants import (
    BLOCK_SIZE,
    CANCEL_FADE_SECONDS,
    CANCEL_TIMEOUT_SECONDS,
    DTYPE,
    STREAM_POLL_SECONDS,
    STREAM_TIMEOUT_MARGIN_SECONDS,
)
from acoustics.devices import DevicePair
from acoustics.storage import utc_now


@dataclass
class CaptureResult:
    recording: np.ndarray
    submitted_output: np.ndarray
    status: dict


@contextmanager
def cancellation_signals():
    cancelled = threading.Event()
    previous = {}

    def stop(signum, frame):
        cancelled.set()

    for signum in (signal.SIGINT, signal.SIGTERM):
        previous[signum] = signal.signal(signum, stop)
    try:
        yield cancelled
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


def levels(recording: np.ndarray, clip_threshold: float):
    if not recording.size:
        return {"frames": 0, "peak_dbfs": None, "rms_dbfs": None}
    finite = bool(np.isfinite(recording).all())
    if not finite:
        return {"frames": len(recording), "finite": False, "peak_dbfs": None, "rms_dbfs": None}
    peak = float(np.max(np.abs(recording)))
    rms = float(np.sqrt(np.mean(np.square(recording, dtype=np.float64))))
    return {
        "frames": len(recording),
        "finite": True,
        "peak_linear": peak,
        "rms_linear": rms,
        "peak_dbfs": float(20 * np.log10(peak)) if peak else None,
        "rms_dbfs": float(20 * np.log10(rms)) if rms else None,
        "zero_level_convention": "null dBFS represents digital silence, not 0 dBFS",
        "samples_at_or_above_clip_threshold": int(np.count_nonzero(np.abs(recording) >= clip_threshold)),
    }


def record(config: Config, devices: DevicePair, playback: np.ndarray, cancelled):
    recording = np.empty(config.total_frames, dtype=DTYPE)
    submitted = np.zeros_like(playback)
    callback_capacity = config.total_frames // BLOCK_SIZE
    timings = np.zeros((callback_capacity, 3), dtype=np.float64)
    fade_frames = min(round(CANCEL_FADE_SECONDS * config.audio.sample_rate), BLOCK_SIZE)
    cancel_ramp = np.linspace(1, 0, fade_frames, dtype=DTYPE)
    finished = threading.Event()
    position = 0
    callback_count = 0
    state = "recording"
    reason = None
    callback_flags = []
    latency = None
    actual_sample_rate = None
    started_at = utc_now()
    started = time.monotonic()

    def callback(indata, outdata, frames, timing, status):
        nonlocal position, callback_count, state, reason
        outdata.fill(0)
        try:
            if frames != BLOCK_SIZE or position + frames > len(recording):
                state, reason = "failed", f"Unexpected callback frame count: {frames} at {position}"
                raise sd.CallbackAbort
            start = position
            end = start + frames
            recording[start:end] = indata[:, config.audio.input_channel - 1]
            timings[callback_count] = (
                timing.inputBufferAdcTime, timing.currentTime, timing.outputBufferDacTime
            )
            callback_count += 1
            position = end
            if status:
                callback_flags.append({"frame": start, "flags": str(status)})
                state, reason = "failed", f"Audio callback status at frame {start}: {status}"
                raise sd.CallbackAbort
            # Small block-local checks stop unsafe/corrupt capture before the next sweep.
            samples = recording[start:end]
            if not np.isfinite(samples).all():
                state, reason = "failed", f"Nonfinite input at frame {start}"
                raise sd.CallbackAbort
            if np.max(np.abs(samples)) >= config.safety.clip_threshold:
                state, reason = "failed", f"Input reached clipping threshold at frame {start}"
                raise sd.CallbackAbort
            outdata[:] = playback[start:end]
            if cancelled.is_set():
                outdata[:fade_frames] *= cancel_ramp[:, None]
                outdata[fade_frames:] = 0
                submitted[start:end] = outdata
                state, reason = "aborted", "Operator cancelled capture"
                raise sd.CallbackStop
            submitted[start:end] = outdata
            if end == len(recording):
                state = "complete"
                raise sd.CallbackStop
        except (sd.CallbackAbort, sd.CallbackStop):
            raise
        except Exception as error:
            outdata.fill(0)
            state, reason = "failed", f"Callback error: {type(error).__name__}: {error}"
            raise sd.CallbackAbort from error

    try:
        if cancelled.is_set():
            state, reason = "aborted", "Cancelled before stream opened"
        else:
            with closing(sd.Stream(
                device=(devices.input["index"], devices.output["index"]),
                samplerate=config.audio.sample_rate,
                channels=(config.audio.input_channel, config.audio.output_channel),
                dtype=DTYPE,
                blocksize=BLOCK_SIZE,
                dither_off=True,
                callback=callback,
                finished_callback=finished.set,
            )) as stream:
                latency = list(stream.latency)
                actual_sample_rate = stream.samplerate
                if actual_sample_rate != config.audio.sample_rate:
                    raise RuntimeError(f"Unexpected stream sample rate: {actual_sample_rate}")
                if cancelled.is_set():
                    state, reason = "aborted", "Cancelled before stream started"
                    finished.set()
                else:
                    stream.start()
                deadline = time.monotonic() + config.duration_seconds + STREAM_TIMEOUT_MARGIN_SECONDS
                cancel_deadline = None
                while not finished.wait(STREAM_POLL_SECONDS):
                    now = time.monotonic()
                    if cancelled.is_set() and cancel_deadline is None:
                        cancel_deadline = now + CANCEL_TIMEOUT_SECONDS
                    if cancel_deadline is not None and now >= cancel_deadline:
                        stream.abort()
                        state, reason = "aborted", "Cancellation timeout; aborted audio stream"
                        break
                    if now >= deadline:
                        stream.abort()
                        state, reason = "failed", "Audio stream timed out"
                        break
                    if not stream.active:
                        if state == "recording":
                            state, reason = "failed", "Audio stream stopped before capture completed"
                        break
    except Exception as error:
        state, reason = "failed", f"Audio stream error: {type(error).__name__}: {error}"
    if state == "recording":
        state, reason = "failed", "Stream finished without a complete capture"
    if state == "complete" and position != config.total_frames:
        state, reason = "failed", "Captured frame count does not match the requested frame count"
    captured = recording[:position]
    capture_levels = levels(captured, config.safety.clip_threshold)
    if state == "complete" and capture_levels.get("peak_linear") == 0:
        state, reason = "failed", "Recording is digital silence; check permission, input selection, and gain"
    return CaptureResult(
        recording=captured,
        submitted_output=submitted[:position],
        status={
            "acquisition": state,
            "reason": reason,
            "started_at": started_at,
            "ended_at": utc_now(),
            "elapsed_seconds": time.monotonic() - started,
            "requested_frames": config.total_frames,
            "captured_frames": position,
            "actual_stream_sample_rate": actual_sample_rate,
            "reported_stream_latency_seconds": latency,
            "callback_flags": callback_flags,
            "callback_time_columns": ["inputBufferAdcTime", "currentTime", "outputBufferDacTime"],
            "callback_times": timings[:callback_count].tolist(),
            "levels": capture_levels,
            "pre_sweep_levels": levels(captured[:config.pre_frames], config.safety.clip_threshold),
            "review": "pending review",
            "decay_metrics": "unavailable: acquisition-only version",
            "output_delivery_verified": False,
        },
    )
