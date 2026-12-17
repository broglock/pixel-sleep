"""Working out which raw PPG slots are red, infrared and green.

The frame the sensor delivers is one value per LED and photodiode time slot.
Google publishes neither the width nor the order, and not every slot is driven,
so the mapping has to be measured. The watch app stores its own guess; this
repeats the work off-device where a whole night is available instead of a
30 second probe.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .beats import bandpass


@dataclass
class ChannelStats:
    index: int
    dc: float
    ac: float
    perfusion_index: float
    dominant_hz: float
    active: bool


def profile(values: np.ndarray, fs: float, max_seconds: float = 300.0
            ) -> list[ChannelStats]:
    """Score every slot on how much pulse it carries."""
    n = min(values.shape[0], int(fs * max_seconds))
    stats: list[ChannelStats] = []
    for i in range(values.shape[1]):
        x = np.nan_to_num(values[:n, i].astype(np.float64))
        if x.size < int(fs * 5) or np.allclose(x, x[0]):
            stats.append(ChannelStats(i, float(x.mean()) if x.size else 0.0,
                                      0.0, 0.0, 0.0, False))
            continue
        dc = float(x.mean())
        filt = bandpass(x, fs, 0.7, 4.0)
        ac = float(np.std(filt))
        # An undriven slot sits at zero, where AC/DC explodes. Treating it
        # as no perfusion keeps the table readable and the ranking honest.
        pi = ac / abs(dc) * 100.0 if abs(dc) > 1.0 else 0.0
        freqs = np.fft.rfftfreq(filt.size, 1.0 / fs)
        mag = np.abs(np.fft.rfft(filt * np.hanning(filt.size)))
        band = (freqs >= 0.6) & (freqs <= 4.0)
        dom = float(freqs[band][np.argmax(mag[band])]) if band.any() else 0.0
        stats.append(ChannelStats(i, dc, ac, pi, dom, abs(dc) > 1.0 and ac > 1e-9))
    return stats


def identify(stats: list[ChannelStats]) -> dict:
    """Best guess at red, infrared and green slots.

    Green penetrates least and gives the strongest wrist pulse, so the slot with
    the best perfusion index at a plausible heart rate is taken as green. Of the
    remaining driven slots the two with a pulse are assigned red then infrared
    by increasing DC level, the ordering reported for this hardware.
    """
    active = [s for s in stats if s.active]
    if not active:
        return {"red": -1, "ir": -1, "green": -1, "confidence": "none"}

    pulsing = [s for s in active if 0.7 <= s.dominant_hz <= 3.5]
    green = max(pulsing or active, key=lambda s: s.perfusion_index)
    rest = sorted(
        [s for s in active if s.index != green.index and 0.6 <= s.dominant_hz <= 4.0],
        key=lambda s: abs(s.dc),
    )
    red = rest[0] if len(rest) > 0 else None
    ir = rest[1] if len(rest) > 1 else None

    if red is not None and ir is not None:
        conf = "good" if min(red.perfusion_index, ir.perfusion_index) > 0.05 else "weak"
    else:
        conf = "insufficient"

    return {
        "red": red.index if red else -1,
        "ir": ir.index if ir else -1,
        "green": green.index,
        "confidence": conf,
    }


def table(stats: list[ChannelStats]) -> str:
    lines = ["slot          DC       AC     PI%     Hz  driven"]
    for s in stats:
        lines.append(
            f"{s.index:>4} {s.dc:>12.0f} {s.ac:>8.1f} {s.perfusion_index:>7.3f} "
            f"{s.dominant_hz:>6.2f}  {'yes' if s.active else 'no'}"
        )
    return "\n".join(lines)
