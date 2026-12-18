"""Sleep period detection from wrist movement.

Everything downstream is expressed per hour of sleep, so the night needs a
start and an end before any index means anything. Movement alone is enough for
that: the Cole-Kripke style approach scores each epoch from a weighted sum of
activity in the surrounding epochs, then a rescoring pass removes the brief
wake epochs that movement alone over-calls.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class SleepPeriod:
    onset_s: float
    conclusion_s: float
    epochs_t: np.ndarray
    asleep: np.ndarray

    @property
    def duration_h(self) -> float:
        return max(0.0, (self.conclusion_s - self.onset_s) / 3600.0)

    @property
    def total_sleep_h(self) -> float:
        if self.epochs_t.size < 2:
            return 0.0
        dt = float(np.median(np.diff(self.epochs_t)))
        inside = (self.epochs_t >= self.onset_s) & (self.epochs_t <= self.conclusion_s)
        return min(float((self.asleep & inside).sum()) * dt / 3600.0,
                   self.duration_h)

    @property
    def efficiency_pct(self) -> float:
        d = self.duration_h
        if d <= 0:
            return 0.0
        return round(min(100.0, 100.0 * self.total_sleep_h / d), 1)

    @property
    def waso_min(self) -> float:
        return round(max(0.0, (self.duration_h - self.total_sleep_h) * 60.0), 1)


def activity_counts(accel_t: np.ndarray, accel_xyz: np.ndarray,
                    epoch_s: float = 30.0) -> tuple[np.ndarray, np.ndarray]:
    """Per-epoch movement, as the summed absolute change in acceleration."""
    if accel_t.size < 10:
        return np.empty(0), np.empty(0)
    mag = np.linalg.norm(np.nan_to_num(accel_xyz[:, :3]), axis=1)
    delta = np.abs(np.diff(mag, prepend=mag[0]))
    edges = np.arange(accel_t[0], accel_t[-1], epoch_s)
    if edges.size < 3:
        return np.empty(0), np.empty(0)
    idx = np.searchsorted(accel_t, edges)
    counts = np.array([
        delta[idx[i] : idx[i + 1]].sum() for i in range(idx.size - 1)
    ])
    return edges[:-1] + epoch_s / 2.0, counts


# Activity count, per 30 s epoch at 25 Hz, at which an epoch reads as clearly
# awake. Measured on a Pixel Watch 3: a still wrist gives about 17 to 24, a
# person up and moving 76 to 919. With the scoring weights below an epoch tips
# to wake at three quarters of this value, about 60.
WAKE_REFERENCE_COUNT = 80.0
REFERENCE_RATE_HZ = 25.0


def score(epochs_t: np.ndarray, counts: np.ndarray,
          accel_rate_hz: float = REFERENCE_RATE_HZ) -> SleepPeriod:
    if epochs_t.size < 10:
        return SleepPeriod(0.0, 0.0, epochs_t, np.zeros(epochs_t.size, bool))

    # A fixed physical reference rather than the night's own percentile: a
    # relative scale calls any uniformly active recording sleep. Counts are sums
    # over the epoch, so the reference scales with the sample rate.
    ref = WAKE_REFERENCE_COUNT * (accel_rate_hz / REFERENCE_RATE_HZ)
    a = counts / ref

    w = np.array([0.04, 0.20, 1.00, 0.20, 0.04])
    pad = np.pad(a, (2, 2), mode="edge")
    sc = np.convolve(pad, w, mode="valid") * 0.9
    asleep = sc < 1.0

    asleep = _rescore(asleep)

    if not asleep.any():
        return SleepPeriod(float(epochs_t[0]), float(epochs_t[-1]), epochs_t, asleep)

    # Onset is the first run of sustained sleep, conclusion the last, so a few
    # minutes of stillness before getting into bed does not count as the night.
    runs = _runs(asleep)
    dt = float(np.median(np.diff(epochs_t)))
    sustained = [r for r in runs if (r[1] - r[0] + 1) * dt >= 600]
    if not sustained:
        sustained = runs
    onset = float(epochs_t[sustained[0][0]])
    conclusion = float(epochs_t[sustained[-1][1]])
    return SleepPeriod(onset, conclusion, epochs_t, asleep)


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    out, i = [], 0
    while i < mask.size:
        if not mask[i]:
            i += 1
            continue
        j = i
        while j + 1 < mask.size and mask[j + 1]:
            j += 1
        out.append((i, j))
        i = j + 1
    return out


def _rescore(asleep: np.ndarray) -> np.ndarray:
    """Webster rescoring: wake runs shorter than a few epochs become sleep."""
    out = asleep.copy()
    for start, end in _runs(~out):
        if (end - start + 1) <= 3 and start > 0 and end < out.size - 1:
            out[start : end + 1] = True
    return out
