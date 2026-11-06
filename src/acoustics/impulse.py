import numpy as np

from acoustics.constants import MAX_ANALYSIS_FFT_FRAMES


def convolution_frames(first_frames: int, second_frames: int):
    if first_frames < 1 or second_frames < 1:
        raise ValueError("Linear convolution requires nonempty inputs")
    frames = first_frames + second_frames - 1
    fft_frames = 1 << (frames - 1).bit_length()
    if fft_frames > MAX_ANALYSIS_FFT_FRAMES:
        raise ValueError(
            f"Analysis requires {fft_frames} FFT frames; limit is {MAX_ANALYSIS_FFT_FRAMES}. "
            "This capture exceeds the offline analysis memory bound."
        )
    return frames, fft_frames


def linear_convolve(first: np.ndarray, second: np.ndarray):
    first = np.asarray(first, dtype=np.float64)
    second = np.asarray(second, dtype=np.float64)
    if first.ndim != 1 or second.ndim != 1:
        raise ValueError("Linear convolution requires mono arrays")
    if not np.isfinite(first).all() or not np.isfinite(second).all():
        raise ValueError("Linear convolution inputs must be finite")
    frames, fft_frames = convolution_frames(len(first), len(second))
    spectrum = np.fft.rfft(first, n=fft_frames)
    spectrum *= np.fft.rfft(second, n=fft_frames)
    result = np.fft.irfft(spectrum, n=fft_frames)[:frames].copy()
    if not np.isfinite(result).all():
        raise ValueError("Linear convolution produced nonfinite samples")
    return result


def make_inverse(sweep: np.ndarray, start_hz: float, end_hz: float):
    sweep = np.asarray(sweep, dtype=np.float64)
    if sweep.ndim != 1 or len(sweep) < 2 or not np.isfinite(sweep).all():
        raise ValueError("Inverse filter requires a finite mono sweep with at least two samples")
    if not np.isfinite([start_hz, end_hz]).all() or not 0 < start_hz < end_hz:
        raise ValueError("Inverse filter requires finite, positive, increasing sweep frequencies")
    log_ratio = np.log(end_hz / start_hz)
    weights = np.exp(-np.arange(len(sweep), dtype=np.float64) * log_ratio / len(sweep))
    inverse = sweep[::-1] * weights
    # At N-1, convolution is sum(x[n] * inverse[N-1-n]); set this reference peak to one.
    normalization = float(np.dot(sweep, inverse[::-1]))
    if not np.isfinite(normalization) or normalization <= 0:
        raise ValueError("Sweep has no usable inverse-filter normalization")
    inverse /= normalization
    return inverse, {
        "frames": len(sweep),
        "start_hz": start_hz,
        "end_hz": end_hz,
        "log_frequency_ratio": float(log_ratio),
        "formula": "q[k] = x[N-1-k] * exp(-k * log(f_end/f_start) / N) / C",
        "normalization_formula": "C = sum(x[n]^2 * exp(-(N-1-n) * log(f_end/f_start) / N))",
        "normalization_divisor": normalization,
        "reference_zero_frame": len(sweep) - 1,
        "scaling": "An isolated unit-gain delayed copy of the archived sweep has unit response at its delay",
        "limitation": "Recovery is the system convolved with a finite-bandwidth, tapered reference kernel, not an ideal delta",
    }
