import numpy as np

from acoustics.config import Config
from acoustics.constants import DTYPE


def make_excitation(config: Config):
    sweep = config.sweep
    sample_rate = config.audio.sample_rate
    duration = config.sweep_frames / sample_rate
    time = np.arange(config.sweep_frames, dtype=np.float64) / sample_rate
    log_ratio = np.log(sweep.end_hz / sweep.start_hz)
    phase = 2 * np.pi * sweep.start_hz * duration / log_ratio * np.expm1(
        time * log_ratio / duration
    )
    signal = np.sin(phase)
    fade_frames = round(sweep.fade_seconds * sample_rate)
    ramp = (1 - np.cos(np.linspace(0, np.pi, fade_frames))) / 2
    signal[:fade_frames] *= ramp
    signal[-fade_frames:] *= ramp[::-1]
    peak = np.max(np.abs(signal))
    if not np.isfinite(peak) or peak == 0:
        raise ValueError("Sweep generation produced an invalid waveform")
    signal *= 10 ** (sweep.peak_dbfs / 20) / peak
    output = np.zeros((config.total_frames, config.audio.output_channel), dtype=DTYPE)
    output[
        config.pre_frames:config.pre_frames + config.sweep_frames,
        config.audio.output_channel - 1,
    ] = signal
    if not np.isfinite(output).all():
        raise ValueError("Excitation contains nonfinite samples")
    return output
