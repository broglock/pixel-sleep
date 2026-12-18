"""Beat detection on wrist PPG, and the two series CPC needs.

CPC couples a heart-period series with a respiration series. From a single
PPG channel both come out of the same beat train: the intervals between beats
give heart period, and the beat-to-beat pulse amplitude gives the respiration
surrogate, which is the PPG analogue of the R-wave amplitude series used in the
original ECG-based method.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import interpolate, signal


@dataclass
class BeatSeries:
    t_beat: np.ndarray       # beat times, seconds
    ibi: np.ndarray          # interval preceding each beat after the first, s
    t_ibi: np.ndarray        # time of each interval, seconds
    amplitude: np.ndarray    # pulse amplitude at each beat
    valid: np.ndarray        # per-interval validity after artefact rejection


def bandpass(x: np.ndarray, fs: float, low: float, high: float, order: int = 4) -> np.ndarray:
    nyq = fs / 2.0
    high = min(high, nyq * 0.95)
    b, a = signal.butter(order, [low / nyq, high / nyq], btype="band")
    return signal.filtfilt(b, a, x)


def detect_beats(ppg: np.ndarray, fs: float) -> BeatSeries:
    """Find beats in one PPG channel.

    Peak picking runs on a 0.5-8 Hz band, which keeps the systolic upstroke and
    discards both baseline wander and slot noise. Peak times are then refined by
    parabolic interpolation, because at 100 Hz a whole-sample peak quantises the
    interval series to 10 ms and that noise lands straight in the HF band CPC
    cares about.
    """
    x = np.asarray(ppg, dtype=np.float64)
    x = x[np.isfinite(x)] if np.isnan(x).any() else x
    if x.size < int(fs * 10):
        return BeatSeries(*(np.empty(0) for _ in range(4)), np.empty(0, dtype=bool))

    filt = bandpass(x, fs, 0.5, 8.0)

    # Normalise by a rolling scale so a drifting contact does not change the
    # effective peak threshold over the night.
    win = int(fs * 4)
    pad = np.pad(filt, (win, win), mode="reflect")
    scale = np.sqrt(
        np.convolve(pad**2, np.ones(win) / win, mode="same")[win:-win]
    )
    scale[scale < 1e-12] = 1e-12
    norm = filt / scale

    min_dist = int(0.30 * fs)      # 200 bpm ceiling
    peaks, props = signal.find_peaks(norm, distance=min_dist, prominence=0.4)
    if peaks.size < 8:
        return BeatSeries(*(np.empty(0) for _ in range(4)), np.empty(0, dtype=bool))

    # Sub-sample peak location.
    t_beat = np.empty(peaks.size)
    for i, p in enumerate(peaks):
        if 0 < p < norm.size - 1:
            y0, y1, y2 = norm[p - 1], norm[p], norm[p + 1]
            denom = y0 - 2 * y1 + y2
            shift = 0.5 * (y0 - y2) / denom if abs(denom) > 1e-12 else 0.0
            shift = float(np.clip(shift, -0.5, 0.5))
        else:
            shift = 0.0
        t_beat[i] = (p + shift) / fs

    # Pulse amplitude: systolic peak minus the preceding trough.
    amp = np.empty(peaks.size)
    for i, p in enumerate(peaks):
        lo = peaks[i - 1] if i > 0 else max(0, p - min_dist)
        seg = filt[lo : p + 1]
        amp[i] = filt[p] - seg.min() if seg.size else 0.0

    ibi = np.diff(t_beat)
    t_ibi = t_beat[1:]
    valid = _reject_artefacts(ibi)
    return BeatSeries(t_beat, ibi, t_ibi, amp, valid)


def _reject_artefacts(ibi: np.ndarray) -> np.ndarray:
    """Physiological range plus a local-median test for ectopic and missed beats."""
    if ibi.size == 0:
        return np.empty(0, dtype=bool)
    ok = (ibi > 0.30) & (ibi < 2.0)
    if ok.sum() < 5:
        return ok

    k = 11
    pad = k // 2
    padded = np.pad(ibi, (pad, pad), mode="edge")
    med = np.array([np.median(padded[i : i + k]) for i in range(ibi.size)])
    with np.errstate(divide="ignore", invalid="ignore"):
        dev = np.abs(ibi - med) / np.where(med > 0, med, np.nan)
    ok &= np.nan_to_num(dev, nan=1.0) < 0.20
    return ok


def motion_mask(accel_t: np.ndarray, accel_xyz: np.ndarray, grid_t: np.ndarray,
                threshold: float | None = None) -> np.ndarray:
    """True where the wrist was moving enough to spoil the optical signal.

    Activity is the standard deviation of the acceleration magnitude in a
    sliding 10 s window, which separates a still wrist from a turn or a reach
    without being thrown off by the orientation of the arm.

    The threshold adapts to the night's own noise floor, because that depends on
    how the watch is worn, but it is clamped to a physical range. A still wrist
    reads about 0.016 m/s^2; deliberate movement reads 0.15 and up. Without the
    upper clamp, a recording that is active throughout raises its own median so
    far that nothing counts as movement: a six-minute awake test on a Pixel
    Watch 3 had a median of 0.79 and flagged almost nothing.
    """
    if accel_t.size == 0:
        return np.zeros(grid_t.size, dtype=bool)
    mag = np.linalg.norm(np.nan_to_num(accel_xyz[:, :3]), axis=1)
    fs = 1.0 / max(np.median(np.diff(accel_t)), 1e-6)
    win = max(int(fs * 10), 3)
    n = mag.size
    trim = (n // win) * win
    if trim < win:
        return np.zeros(grid_t.size, dtype=bool)
    blocks = mag[:trim].reshape(-1, win)
    act = blocks.std(axis=1)
    block_t = accel_t[: trim : win] + (win / fs) / 2

    if threshold is None:
        quiet = np.median(act)
        threshold = float(np.clip(4.0 * quiet, 0.02, 0.15))

    return np.interp(grid_t, block_t, act, left=act[0], right=act[-1]) > threshold


def to_uniform(t: np.ndarray, y: np.ndarray, fs_out: float = 2.0,
               t_end: float | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Cubic-spline resample an irregular series onto a uniform grid.

    CPC is defined on series sampled at 2 Hz, so this is the step that takes the
    beat-indexed series into the time domain the spectral work needs.
    """
    if t.size < 4:
        return np.empty(0), np.empty(0)
    t_end = float(t[-1]) if t_end is None else t_end
    grid = np.arange(float(t[0]), t_end, 1.0 / fs_out)
    if grid.size < 8:
        return np.empty(0), np.empty(0)
    f = interpolate.CubicSpline(t, y, extrapolate=False)
    out = f(grid)
    # Spline edges and any gap wider than a few beats come back as nan; carry
    # the nearest good value rather than inventing a trend across the hole.
    bad = ~np.isfinite(out)
    if bad.any():
        good = ~bad
        if good.sum() < 4:
            return np.empty(0), np.empty(0)
        out[bad] = np.interp(grid[bad], grid[good], out[good])
    return grid, out


def series_for_cpc(beats: BeatSeries, fs_out: float = 2.0,
                   keep: np.ndarray | None = None
                   ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return (time, heart period, respiration surrogate) on a uniform grid."""
    v = beats.valid.copy()
    if keep is not None:
        v &= keep
    if v.sum() < 32:
        return np.empty(0), np.empty(0), np.empty(0)

    t = beats.t_ibi[v]
    period = beats.ibi[v]
    # Amplitude is indexed by beat; the interval series drops the first beat.
    amp = beats.amplitude[1:][v]

    grid, p = to_uniform(t, period, fs_out)
    if grid.size == 0:
        return np.empty(0), np.empty(0), np.empty(0)
    _, a = to_uniform(t, amp, fs_out, t_end=float(t[-1]))
    n = min(grid.size, p.size, a.size)
    return grid[:n], p[:n], a[:n]
