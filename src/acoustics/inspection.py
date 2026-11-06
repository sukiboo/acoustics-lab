from html import escape

import numpy as np


PLOT_WIDTH = 1100
PANEL_HEIGHT = 280
HEADER_HEIGHT = 70
LEFT_MARGIN = 110
RIGHT_MARGIN = 40
VERTICAL_MARGIN = 55
ENVELOPE_BINS = 800
TICK_INTERVALS = 4
REFERENCE_HALF_WINDOW_SECONDS = 0.01


def inspection_svg(recording, reference, window, sample_rate, candidate_frame):
    center = len(reference) // 2
    radius = round(REFERENCE_HALF_WINDOW_SECONDS * sample_rate)
    reference_start = max(0, center - radius)
    reference_end = min(len(reference), center + radius + 1)
    panels = (
        ("Raw recording — input amplitude (full-scale = 1)", recording, 0.0, "Recording time (s)"),
        (
            "Reference kernel — finite-bandwidth response, not an ideal impulse",
            reference[reference_start:reference_end], (reference_start - center) / sample_rate,
            "Time relative to reference center (s)",
        ),
        (
            "Recovered inspection window — isolated-reference-peak gain, not SPL",
            window, -candidate_frame / sample_rate, "Time relative to candidate peak (s; not validated arrival)",
        ),
    )
    height = HEADER_HEIGHT + PANEL_HEIGHT * len(panels)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{PLOT_WIDTH}" height="{height}" viewBox="0 0 {PLOT_WIDTH} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        '<g font-family="sans-serif" font-size="13" fill="#222">',
        '<text x="20" y="28" font-size="20">Provisional impulse-response inspection — no reverberation estimate</text>',
        '<text x="20" y="51">Min/max envelopes preserve extrema; panels use separate amplitude scales. Raw audio is unchanged.</text>',
    ]
    plot_width = PLOT_WIDTH - LEFT_MARGIN - RIGHT_MARGIN
    plot_height = PANEL_HEIGHT - 2 * VERTICAL_MARGIN
    for panel, (title, samples, start_seconds, label) in enumerate(panels):
        top = HEADER_HEIGHT + panel * PANEL_HEIGHT + VERTICAL_MARGIN
        midpoint = top + plot_height / 2
        peak = float(np.max(np.abs(samples))) or 1.0
        duration = max(len(samples) - 1, 1) / sample_rate
        parts.append(f'<text x="20" y="{top - 22}">{escape(title)}</text>')
        parts.append(f'<rect x="{LEFT_MARGIN}" y="{top}" width="{plot_width}" height="{plot_height}" fill="none" stroke="#bbb"/>')
        parts.append(f'<path d="M {LEFT_MARGIN} {midpoint} h {plot_width}" stroke="#ddd"/>')
        for value in (-peak, 0, peak):
            y = midpoint - value * plot_height / (2 * peak)
            parts.append(f'<text x="{LEFT_MARGIN - 8}" y="{y + 4}" text-anchor="end">{value:.3g}</text>')
        for tick in range(TICK_INTERVALS + 1):
            fraction = tick / TICK_INTERVALS
            x = LEFT_MARGIN + fraction * plot_width
            value = start_seconds + fraction * duration
            parts.append(f'<text x="{x}" y="{top + plot_height + 20}" text-anchor="middle">{value:.3f}</text>')
        if start_seconds <= 0 <= start_seconds + duration:
            x = LEFT_MARGIN - start_seconds / duration * plot_width
            parts.append(f'<path d="M {x} {top} v {plot_height}" stroke="#b33" stroke-dasharray="4 4"/>')
        step = max(1, (len(samples) + ENVELOPE_BINS - 1) // ENVELOPE_BINS)
        bounds = ([], [])
        for start in range(0, len(samples), step):
            end = min(start + step, len(samples))
            x = LEFT_MARGIN + (start + end - 1) / 2 / max(len(samples) - 1, 1) * plot_width
            for points, value in zip(bounds, (np.min(samples[start:end]), np.max(samples[start:end]))):
                y = midpoint - float(value) * plot_height / (2 * peak)
                points.append(f"{x:.2f},{y:.2f}")
        for points in bounds:
            parts.append(f'<polyline points="{" ".join(points)}" fill="none" stroke="#246399" stroke-width="1"/>')
        parts.append(f'<text x="{LEFT_MARGIN + plot_width / 2}" y="{top + plot_height + 42}" text-anchor="middle">{escape(label)}</text>')
    parts.append("</g></svg>\n")
    return "\n".join(parts)
