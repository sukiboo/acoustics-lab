import hashlib
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
from scipy.io import wavfile
from scipy.signal import butter, sosfilt

ROOT = Path(__file__).resolve().parent
BANDS = (500, 1000, 2000, 4000)
BIN_SECONDS = 0.02
FILTER_ORDER = 3
IR_WINDOWS = ((1.8, 2.3), (2.3, 2.8), (3.0, 3.5), (3.5, 4.0), (4.0, 4.5))
RAW_WINDOWS = ((0.25, 1.75), (13.5, 15.0), (15.0, 16.5))
POWER_FLOOR = 1e-300
RAW_PLOT_LIMITS = (-75, -25)
COMPARE_WINDOW_SECONDS = (0.04, 0.35)

def db(power):
    return 10 * np.log10(np.maximum(power, POWER_FLOOR))


def envelope(power, rate):
    chunk = round(BIN_SECONDS * rate)
    length = len(power) // chunk * chunk
    return np.arange(length // chunk) * BIN_SECONDS, power[:length].reshape(-1, chunk).mean(axis=1)


items = json.loads((ROOT / 'analyses.json').read_text())
report = {'scope': 'Exploratory waveform/repeatability review, not validated acoustic SNR or T20', 'script_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), 'runs': []}
figure, axes = plt.subplots(5, 2, figsize=(14, 16))
band_envelopes = {band: [] for band in BANDS}
for item in items:
    run = Path(item['run'])
    analysis = Path(item['result']['path'])
    rate, raw = wavfile.read(run / 'recording.wav')
    raw = raw.astype(np.float64).reshape(-1)
    metadata = json.loads((analysis / 'impulse-metadata.json').read_text())
    ir_rate, response = wavfile.read(analysis / 'impulse-response.wav')
    response = response.astype(np.float64)
    if ir_rate != rate:
        raise ValueError('Raw/IR sample rates differ')
    start = metadata['candidate_peak_frame']
    end = metadata['full_overlap_frames_half_open'][1]
    raw_time, raw_env = envelope(raw ** 2, rate)
    axes[0, 0].plot(raw_time, db(raw_env), label=run.name, alpha=0.8)
    axes[0, 1].plot(raw_time, db(raw_env), label=run.name, alpha=0.8)
    raw_windows = []
    for a, b in RAW_WINDOWS:
        power = raw[round(a * rate):round(b * rate)] ** 2
        _, window_env = envelope(power, rate)
        raw_windows.append({'window_seconds': [a, b], 'rms_dbfs': float(db(power.mean())), 'max_bin_above_median_db': float(db(window_env.max() / np.median(window_env)))})
    entry = {'run': run.name, 'candidate_delay_seconds': item['result']['candidate_delay_seconds'], 'raw_windows': raw_windows, 'bands': []}
    for row, band in enumerate(BANDS, start=1):
        sos = butter(FILTER_ORDER, [band / np.sqrt(2), band * np.sqrt(2)], btype='bandpass', fs=rate, output='sos')
        power = sosfilt(sos, response)[start:end] ** 2
        time, env = envelope(power, rate)
        band_envelopes[band].append(db(env[(time >= COMPARE_WINDOW_SECONDS[0]) & (time < COMPARE_WINDOW_SECONDS[1])]))
        tail = [float(power[round(a * rate):round(b * rate)].mean()) for a, b in IR_WINDOWS]
        axes[row, 0].plot(time, db(env), label=run.name, alpha=0.8)
        axes[row, 1].plot(time, db(env), label=run.name, alpha=0.8)
        entry['bands'].append({'center_hz': band, 'tail_windows_seconds': IR_WINDOWS, 'tail_powers': tail, 'tail_window_range_db': float(db(max(tail) / min(tail))), 'peak_bin_to_max_tail_db': float(db(env.max() / max(tail))), 'early_energy_0_to_50ms': float(power[:round(0.05 * rate)].sum()), 'later_energy_50_to_500ms': float(power[round(0.05 * rate):round(0.5 * rate)].sum())})
    report['runs'].append(entry)
report['early_envelope_repeatability'] = {
    'window_seconds': COMPARE_WINDOW_SECONDS,
    'note': 'Post-hoc descriptive spread across candidate-aligned 20 ms bins; not a formal acceptance criterion',
    'bands': [{'center_hz': band, 'median_bin_range_db': float(np.median(np.ptp(values, axis=0))), 'max_bin_range_db': float(np.max(np.ptp(values, axis=0)))} for band, values in band_envelopes.items()],
}
axes[0, 0].set(title='Raw recording: 20 ms mean-square power', xlim=(0, 17), ylim=RAW_PLOT_LIMITS, ylabel='dBFS (RMS)')
axes[0, 1].set(title='Raw late window: look for interruptions', xlim=(12.5, 17), ylim=RAW_PLOT_LIMITS, ylabel='dBFS (RMS)')
for row, band in enumerate(BANDS, start=1):
    axes[row, 0].set(title=f'{band} Hz recovered response — candidate aligned', xlim=(0, 1.5), ylabel='Uncalibrated power dB')
    axes[row, 1].set(title=f'{band} Hz recovered response — extended tail', xlim=(0, 4.7), ylabel='Uncalibrated power dB')
for axis in axes.flat:
    axis.grid(alpha=0.3)
    axis.legend(fontsize=7)
    axis.set_xlabel('Seconds from recording start / IR candidate')
figure.suptitle('Living room P1 — five separate captures; diagnostic only')
figure.tight_layout()
figure.savefig(ROOT / 'waveforms.png', dpi=140)
(ROOT / 'waveforms.json').write_text(json.dumps(report, indent=2, allow_nan=False) + '\n')
print(json.dumps(report, indent=2))
