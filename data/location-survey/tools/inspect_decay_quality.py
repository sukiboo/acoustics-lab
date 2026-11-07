import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
from uuid import uuid4

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import scipy
from scipy.io import wavfile
from scipy.signal import butter, sosfilt

BANDS_HZ = (500, 1000, 2000, 4000)
FILTER_PROTOTYPE_ORDER = 3
ENVELOPE_SECONDS = 0.02
TAIL_WINDOWS_SECONDS = ((1.8, 2.3), (2.3, 2.8))
FIT_DB = (-5, -25)
TRUNCATIONS_SECONDS = (1.5, 2.0, 2.5)
MIN_FIT_R2 = 0.98
MIN_END_CLEARANCE_DB = 10.0
MAX_INTEGRATED_NOISE_FRACTION = 0.05
MAX_TAIL_CHANGE_DB = 3.0
MAX_TRUNCATION_RELATIVE_SPREAD = 0.1
POWER_FLOOR = 1e-300
PLOT_SECONDS = 1.2


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fit_curve(energy, rate):
    curve = 10 * np.log10(np.maximum(energy / energy[0], POWER_FLOOR))
    indices = np.flatnonzero((curve <= FIT_DB[0]) & (curve >= FIT_DB[1]))
    if len(indices) < 3 or curve[-1] > FIT_DB[1]:
        return curve, None
    time = indices / rate
    slope, intercept = np.polyfit(time, curve[indices], 1)
    residual = curve[indices] - (slope * time + intercept)
    r2 = 1 - float(np.sum(residual ** 2) / np.sum((curve[indices] - np.mean(curve[indices])) ** 2))
    return curve, {
        'start_seconds': float(time[0]), 'end_seconds': float(time[-1]),
        'slope_db_per_second': float(slope), 'r_squared': r2,
        'uncompensated_t20_diagnostic_seconds': float(-60 / slope),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('analysis', type=Path)
    parser.add_argument('--rew-json', type=Path)
    args = parser.parse_args()
    source = args.analysis / 'impulse-response.wav'
    metadata_path = args.analysis / 'impulse-metadata.json'
    metadata = json.loads(metadata_path.read_text())
    rate, response = wavfile.read(source)
    response = response.astype(np.float64)
    candidate = metadata['candidate_peak_frame']
    end = metadata['full_overlap_frames_half_open'][1]
    output = Path('results/tool-validation') / f'decay-screen-{uuid4().hex}'
    output.mkdir()
    rew = json.loads(args.rew_json.read_text()) if args.rew_json else {}
    report = {
        'created_at': datetime.now(timezone.utc).isoformat(),
        'source': str(source.resolve()), 'source_sha256': digest(source),
        'metadata_sha256': digest(metadata_path), 'script_sha256': digest(Path(__file__)),
        'python': platform.python_version(), 'numpy': np.__version__, 'scipy': scipy.__version__,
        'sample_rate': rate, 'candidate_frame': candidate,
        'integration_end_frame_exclusive': end,
        'status': 'Exploratory quality screen, NOT accepted room T20; no validated noise compensation or arrival selection',
        'filter': {'octave_centers_hz': BANDS_HZ, 'butterworth_bandpass_prototype_order': FILTER_PROTOTYPE_ORDER, 'causal': True},
        'screening_thresholds': {
            'minimum_fit_r2': MIN_FIT_R2, 'minimum_fit_end_power_clearance_db': MIN_END_CLEARANCE_DB,
            'maximum_integrated_noise_fraction_at_fit_end': MAX_INTEGRATED_NOISE_FRACTION,
            'maximum_tail_window_change_db': MAX_TAIL_CHANGE_DB,
            'maximum_truncation_relative_spread': MAX_TRUNCATION_RELATIVE_SPREAD,
        },
        'tail_windows_seconds': TAIL_WINDOWS_SECONDS, 'envelope_seconds': ENVELOPE_SECONDS,
        'rew_file': str(args.rew_json) if args.rew_json else None,
        'rew_sha256': digest(args.rew_json) if args.rew_json else None,
        'bands': [],
    }
    figure, axes = plt.subplots(len(BANDS_HZ), 2, figsize=(12, 12))
    for row, band in enumerate(BANDS_HZ):
        sos = butter(FILTER_PROTOTYPE_ORDER, [band / np.sqrt(2), band * np.sqrt(2)], btype='bandpass', fs=rate, output='sos')
        filtered = sosfilt(sos, response)
        power = filtered[candidate:end] ** 2
        tail_powers = [float(np.mean(power[round(a * rate):round(b * rate)])) for a, b in TAIL_WINDOWS_SECONDS]
        if not np.isfinite(tail_powers).all() or min(tail_powers) <= 0:
            raise ValueError('Capture does not support the specified diagnostic tail windows')
        tail_power = max(tail_powers)
        energy = np.cumsum(power[::-1])[::-1]
        curve, fit = fit_curve(energy, rate)
        chunk = round(ENVELOPE_SECONDS * rate)
        starts = np.arange(0, len(power), chunk)
        envelope = np.array([np.mean(power[start:start + chunk]) for start in starts])
        reference_power = float(np.max(envelope))
        item = {'center_hz': band, 'uncompensated_fit': fit, 'tail_mean_square': tail_powers,
                'tail_window_change_db': float(abs(10 * np.log10(tail_powers[1] / tail_powers[0]))),
                'peak_envelope_above_late_tail_db': float(10 * np.log10(reference_power / tail_power)),
                'rew_t20_unvalidated_seconds': rew.get(str(float(band)), {}).get('T20')}
        truncation_fits = []
        for seconds in TRUNCATIONS_SECONDS:
            truncated = power[:round(seconds * rate)]
            _, truncated_fit = fit_curve(np.cumsum(truncated[::-1])[::-1], rate)
            truncation_fits.append({'integration_seconds': seconds, 'fit': truncated_fit})
        item['truncation_checks'] = truncation_fits
        failures = []
        if fit:
            fit_end = round(fit['end_seconds'] * rate)
            nearby = power[max(0, fit_end - chunk // 2):min(len(power), fit_end + chunk // 2)]
            clearance = float(10 * np.log10(np.mean(nearby) / tail_power))
            noise_fraction = float(tail_power * (len(power) - fit_end) / energy[fit_end])
            estimates = [fit['uncompensated_t20_diagnostic_seconds']] + [x['fit']['uncompensated_t20_diagnostic_seconds'] for x in truncation_fits if x['fit']]
            spread = float((max(estimates) - min(estimates)) / np.median(estimates))
            item.update(fit_end_power_clearance_db=clearance, integrated_noise_fraction_at_fit_end=noise_fraction, truncation_relative_spread=spread)
            if fit['r_squared'] < MIN_FIT_R2: failures.append('curved or poor linear fit')
            if clearance < MIN_END_CLEARANCE_DB: failures.append('fit end too close to diagnostic tail power')
            if noise_fraction > MAX_INTEGRATED_NOISE_FRACTION: failures.append('late integrated energy substantially affected by diagnostic tail power')
            if spread > MAX_TRUNCATION_RELATIVE_SPREAD: failures.append('sensitive to integration endpoint')
        else:
            failures.append('no usable -5 to -25 dB span')
        if item['tail_window_change_db'] > MAX_TAIL_CHANGE_DB: failures.append('late-window power not stationary by screening threshold')
        item['screening_flags'] = failures
        report['bands'].append(item)
        axes[row, 0].plot(starts / rate, 10 * np.log10(np.maximum(envelope / reference_power, POWER_FLOOR)))
        axes[row, 0].axhline(10 * np.log10(tail_power / reference_power), color='red', linestyle='--', label='Late-window power (not validated noise)')
        axes[row, 0].set(title=f'{band} Hz: 20 ms mean-square envelope', xlim=(0, 2.8), ylim=(-75, 5), ylabel='dB relative to peak bin')
        axes[row, 0].legend(fontsize=7)
        axes[row, 1].plot(np.arange(len(curve)) / rate, curve)
        axes[row, 1].axhline(FIT_DB[0], color='gray', linestyle=':')
        axes[row, 1].axhline(FIT_DB[1], color='gray', linestyle=':')
        if fit:
            axes[row, 1].axvspan(fit['start_seconds'], fit['end_seconds'], alpha=0.15)
        axes[row, 1].set(title=f'{band} Hz: uncompensated backward integration', xlim=(0, PLOT_SECONDS), ylim=(-60, 2), ylabel='dB relative to integrated start')
        for axis in axes[row]:
            axis.grid(alpha=0.3)
            axis.set_xlabel('Seconds after broadband candidate (unvalidated origin)')
    figure.suptitle('Exploratory decay-quality screen — not accepted T20', fontsize=15)
    figure.tight_layout()
    figure.savefig(output / 'decay-quality.png', dpi=130)
    plt.close(figure)
    report['source_unchanged'] = digest(source) == report['source_sha256']
    (output / 'quality.json').write_text(json.dumps(report, indent=2, allow_nan=False) + '\n')
    print(output)
    for band in report['bands']:
        print(json.dumps({key: value for key, value in band.items() if key != 'truncation_checks'}, indent=2))


if __name__ == '__main__':
    main()
