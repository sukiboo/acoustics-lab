from dataclasses import asdict, dataclass, fields, replace
import json
import math
from pathlib import Path
import tomllib

from acoustics.constants import (
    BLOCK_SIZE,
    FULL_SCALE,
    MAX_BUFFER_BYTES,
    MAX_CAPTURE_SECONDS,
    MAX_CHANNELS,
    MAX_OUTPUT_PEAK_DBFS,
    MAX_WAIT_SECONDS,
    MIN_CLIP_THRESHOLD,
    MIN_FREQUENCY_HZ,
    MIN_OUTPUT_PEAK_DBFS,
    MIN_SWEEP_SECONDS,
    SAMPLE_RATES,
)


@dataclass(frozen=True)
class AudioConfig:
    host_api: str
    input_device: str
    output_device: str
    input_channel: int
    output_channel: int
    sample_rate: int


@dataclass(frozen=True)
class SweepConfig:
    start_hz: float
    end_hz: float
    duration_seconds: float
    peak_dbfs: float
    fade_seconds: float


@dataclass(frozen=True)
class CaptureConfig:
    pre_seconds: float
    post_seconds: float
    countdown_seconds: float
    gap_seconds: float
    level_check_seconds: float


@dataclass(frozen=True)
class SafetyConfig:
    max_peak_dbfs: float
    clip_threshold: float


@dataclass(frozen=True)
class Config:
    audio: AudioConfig
    sweep: SweepConfig
    capture: CaptureConfig
    safety: SafetyConfig

    @property
    def pre_frames(self):
        return round(self.capture.pre_seconds * self.audio.sample_rate)

    @property
    def sweep_frames(self):
        return round(self.sweep.duration_seconds * self.audio.sample_rate)

    @property
    def post_frames(self):
        return round(self.capture.post_seconds * self.audio.sample_rate)

    @property
    def total_frames(self):
        frames = self.pre_frames + self.sweep_frames + self.post_frames
        return ((frames + BLOCK_SIZE - 1) // BLOCK_SIZE) * BLOCK_SIZE

    @property
    def duration_seconds(self):
        return self.total_frames / self.audio.sample_rate

    def for_level_check(self):
        config = replace(
            self,
            sweep=replace(self.sweep, duration_seconds=self.capture.level_check_seconds),
        )
        validate(config)
        return config

    def to_toml(self):
        sections = []
        for name, values in asdict(self).items():
            lines = [f"[{name}]"]
            lines.extend(f"{key} = {json.dumps(value)}" for key, value in values.items())
            sections.append("\n".join(lines))
        return "\n\n".join(sections) + "\n"


SECTION_TYPES = {
    "audio": AudioConfig,
    "sweep": SweepConfig,
    "capture": CaptureConfig,
    "safety": SafetyConfig,
}


def load_config(path: Path):
    with path.open("rb") as stream:
        data = tomllib.load(stream)
    if data.keys() != SECTION_TYPES.keys():
        raise ValueError(f"{path}: expected exactly these sections: {', '.join(SECTION_TYPES)}")
    sections = {}
    for name, cls in SECTION_TYPES.items():
        values = data[name]
        expected = {field.name for field in fields(cls)}
        if not isinstance(values, dict) or values.keys() != expected:
            raise ValueError(f"{path}: [{name}] requires exactly: {', '.join(sorted(expected))}")
        for field in fields(cls):
            value = values[field.name]
            allowed = (int, float) if field.type is float else (field.type,)
            if type(value) not in allowed:
                raise ValueError(f"{path}: {name}.{field.name} must be {field.type.__name__}")
            if isinstance(value, (float, int)) and not math.isfinite(value):
                raise ValueError(f"{path}: {name}.{field.name} must be finite")
            if isinstance(value, str) and not value.strip():
                raise ValueError(f"{path}: {name}.{field.name} must not be empty")
        sections[name] = cls(**values)
    config = Config(**sections)
    validate(config)
    return config


def validate(config: Config):
    audio, sweep, capture, safety = (
        config.audio, config.sweep, config.capture, config.safety
    )
    if audio.sample_rate not in SAMPLE_RATES:
        raise ValueError(f"audio.sample_rate must be one of {SAMPLE_RATES}")
    for channel in (audio.input_channel, audio.output_channel):
        if not 1 <= channel <= MAX_CHANNELS:
            raise ValueError(f"Audio channels must be between 1 and {MAX_CHANNELS}")
    if not MIN_FREQUENCY_HZ <= sweep.start_hz < sweep.end_hz < audio.sample_rate / 2:
        raise ValueError("Sweep frequencies must be increasing, >=20 Hz, and below Nyquist")
    if not MIN_SWEEP_SECONDS <= sweep.duration_seconds <= MAX_CAPTURE_SECONDS:
        raise ValueError("Sweep duration is outside the supported bounds")
    if not MIN_SWEEP_SECONDS <= capture.level_check_seconds <= sweep.duration_seconds:
        raise ValueError("Level-check duration must be positive and no longer than the sweep")
    fade_frames = round(sweep.fade_seconds * audio.sample_rate)
    shortest_frames = round(capture.level_check_seconds * audio.sample_rate)
    if fade_frames < 2 or 2 * fade_frames >= shortest_frames:
        raise ValueError("Fades require at least two frames each and must not overlap")
    if not MIN_OUTPUT_PEAK_DBFS <= sweep.peak_dbfs <= safety.max_peak_dbfs <= MAX_OUTPUT_PEAK_DBFS:
        raise ValueError(
            f"Require {MIN_OUTPUT_PEAK_DBFS} <= sweep.peak_dbfs <= "
            f"safety.max_peak_dbfs <= {MAX_OUTPUT_PEAK_DBFS}"
        )
    if not MIN_CLIP_THRESHOLD <= safety.clip_threshold <= FULL_SCALE:
        raise ValueError(f"clip_threshold must be between {MIN_CLIP_THRESHOLD} and {FULL_SCALE}")
    if capture.pre_seconds <= 0 or capture.post_seconds <= 0:
        raise ValueError("Pre-sweep and post-sweep recording durations must be positive")
    if config.pre_frames < 1 or config.post_frames < 1:
        raise ValueError("Pre/post recording must each contain at least one sample")
    for wait in (capture.countdown_seconds, capture.gap_seconds):
        if not 0 <= wait <= MAX_WAIT_SECONDS:
            raise ValueError(f"Countdown and gap must be between 0 and {MAX_WAIT_SECONDS} seconds")
    if config.duration_seconds > MAX_CAPTURE_SECONDS:
        raise ValueError(f"Total recording duration must not exceed {MAX_CAPTURE_SECONDS} seconds")
    # Playback plus submitted-output copy and mono recording; sweep temporaries are extra.
    buffer_bytes = config.total_frames * (2 * audio.output_channel + 1) * 4
    if buffer_bytes > MAX_BUFFER_BYTES:
        raise ValueError(f"Capture buffers exceed the {MAX_BUFFER_BYTES}-byte limit")
