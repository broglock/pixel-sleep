"""Cyclic variation in heart rate, from a slow heart-rate stream.

When breathing stops during sleep, heart rate drifts down; when the pause ends
with a brief arousal, it jumps back up. Repeated pauses leave a sawtooth in the
heart-rate trace with a period of roughly 25 to 120 seconds. Counting those
cycles is an established screen for sleep-disordered breathing (Hayano et al.,
the ACAT method), originally from ECG beat intervals.

This works from what a Pixel Watch hands third-party apps on current firmware:
a heart-rate value every 1.92 seconds, already smoothed by the watch. That is
fast enough to see cycles of 25 seconds and longer, which covers apnoea
cycles, and too slow and too smoothed to see breath-by-breath variation. So
this is a screen for repeated breathing-related events, not a breathing
measurement, and it misses events that leave no mark on heart rate.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import signal

GRID_HZ = 1.0                 # resampling rate for the heart-rate series
BASELINE_S = 300              # window for the slow baseline that is removed
MIN_RISE_BPM = 5.0            # minimum surge above the preceding trough
MAX_RISE_S = 25.0             # the surge has to happen this quickly
CYCLE_MIN_S = 25.0            # shortest interval between surges in a cycle run
CYCLE_MAX_S = 120.0           # longest
MIN_RUN = 3                   # surges in a row before they count as cyclic

SPECTRO_WINDOW_S = 512        # matches the coupling analysis window length
SPECTRO_STEP_S = 128
CYCLIC_BAND = (1 / 120, 1 / 25)   # 0.0083 to 0.04 Hz


@dataclass
class HrSeries:
    t: np.ndarray       # seconds
    bpm: np.ndarray
    quality: np.ndarray # accuracy code per reading


@dataclass
class Surge:
    trough_s: float
    peak_s: float
    rise_bpm: float
    cyclic: bool = False


@dataclass
class CycleResult:
    grid_t: np.ndarray
    hr: np.ndarray            # resampled bpm
    detrended: np.ndarray     # bpm minus slow baseline
    surges: list
    spec_t: np.ndarray
    spec_f: np.ndarray
    spec_p: np.ndarray        # (windows, freqs)
    cyclic_fraction: np.ndarray  # per window: share of power in CYCLIC_BAND


def from_stream(t: np.ndarray, values: np.ndarray, accuracy: np.ndarray,
                min_accuracy: int = 2) -> HrSeries:
    """Clean the raw stream: drop low-confidence and implausible readings."""
    bpm = values[:, 0].astype(float)
    ok = (accuracy >= min_accuracy) & (bpm >= 30) & (bpm <= 200)
    return HrSeries(t[ok], bpm[ok], accuracy[ok])


def resample(hr: HrSeries, gap_s: float = 10.0) -> tuple[np.ndarray, np.ndarray]:
    """Linear resample to GRID_HZ. Gaps longer than gap_s become NaN."""
    if hr.t.size < 10:
        return np.empty(0), np.empty(0)
    grid = np.arange(hr.t[0], hr.t[-1], 1.0 / GRID_HZ)
    y = np.interp(grid, hr.t, hr.bpm)
    idx = np.searchsorted(hr.t, grid)
    idx = np.clip(idx, 1, hr.t.size - 1)
    span = hr.t[idx] - hr.t[idx - 1]
    y[span > gap_s] = np.nan
    return grid, y


def _baseline(y: np.ndarray) -> np.ndarray:
    """Slow baseline by a running median, robust to the surges themselves."""
    k = int(BASELINE_S * GRID_HZ) | 1
    filled = y.copy()
    bad = ~np.isfinite(filled)
    if bad.any():
        good = ~bad
        filled[bad] = np.interp(np.flatnonzero(bad), np.flatnonzero(good), filled[good])
    return signal.medfilt(filled, kernel_size=min(k, (filled.size // 2) * 2 - 1))


def find_surges(grid_t: np.ndarray, d: np.ndarray) -> list[Surge]:
    """Rises of at least MIN_RISE_BPM from a trough within MAX_RISE_S."""
    clean = np.nan_to_num(d, nan=0.0)
    peaks, _ = signal.find_peaks(clean, prominence=MIN_RISE_BPM,
                                 distance=int(CYCLE_MIN_S * GRID_HZ * 0.8))
    out: list[Surge] = []
    look = int(MAX_RISE_S * GRID_HZ)
    for p in peaks:
        lo = max(0, p - look)
        if not np.isfinite(d[lo:p + 1]).all():
            continue
        tr = lo + int(np.argmin(clean[lo:p + 1]))
        rise = clean[p] - clean[tr]
        if rise >= MIN_RISE_BPM and p > tr:
            out.append(Surge(float(grid_t[tr]), float(grid_t[p]), float(rise)))
    return out


def mark_cyclic(surges: list[Surge]) -> None:
    """Flag surges that sit in a run of MIN_RUN or more at apnoea-like spacing."""
    n = len(surges)
    i = 0
    while i < n:
        j = i
        while (j + 1 < n and
               CYCLE_MIN_S <= surges[j + 1].peak_s - surges[j].peak_s <= CYCLE_MAX_S):
            j += 1
        if j - i + 1 >= MIN_RUN:
            for k in range(i, j + 1):
                surges[k].cyclic = True
        i = j + 1


def spectrogram(grid_t: np.ndarray, d: np.ndarray):
    """Heart-rate power spectrum over time, the single-signal analogue of the
    coupling spectrogram. Bright bands between 0.008 and 0.04 Hz are the
    signature of repeated breathing-related cycles."""
    win = int(SPECTRO_WINDOW_S * GRID_HZ)
    step = int(SPECTRO_STEP_S * GRID_HZ)
    if d.size < win:
        return np.empty(0), np.empty(0), np.empty((0, 0)), np.empty(0)
    ts, ps, frac = [], [], []
    f = None
    for s in range(0, d.size - win + 1, step):
        seg = d[s:s + win]
        if np.isnan(seg).mean() > 0.2:
            ts.append(float(grid_t[s + win // 2]))
            ps.append(None)
            frac.append(np.nan)
            continue
        seg = np.nan_to_num(seg - np.nanmean(seg))
        f, p = signal.welch(seg, fs=GRID_HZ, nperseg=min(256, win), noverlap=128,
                            detrend="linear")
        band = (f >= CYCLIC_BAND[0]) & (f <= CYCLIC_BAND[1])
        total = (f >= 0.003) & (f <= 0.25)
        ts.append(float(grid_t[s + win // 2]))
        ps.append(p)
        frac.append(float(p[band].sum() / p[total].sum()) if p[total].sum() > 0 else np.nan)
    if f is None:
        return np.empty(0), np.empty(0), np.empty((0, 0)), np.empty(0)
    P = np.vstack([p if p is not None else np.full(f.size, np.nan) for p in ps])
    return np.asarray(ts), f, P, np.asarray(frac)


def analyse(hr: HrSeries, moving=None) -> CycleResult:
    """Run the cycle analysis.

    moving, if given, is a callable taking an array of times and returning True
    where the wrist was moving. Surges whose rise overlaps movement are dropped
    before cycles are counted: heart rate jumps when you move, and that rise is
    indistinguishable from an arousal by heart rate alone.
    """
    grid, y = resample(hr)
    if grid.size == 0:
        e = np.empty(0)
        return CycleResult(e, e, e, [], e, e, np.empty((0, 0)), e)
    d = y - _baseline(y)
    surges = find_surges(grid, d)
    if moving is not None and surges:
        kept = []
        for sg in surges:
            span = np.arange(sg.trough_s - 5.0, sg.peak_s + 5.0, 1.0)
            if not np.asarray(moving(span)).any():
                kept.append(sg)
        surges = kept
    mark_cyclic(surges)
    st, sf, sp, frac = spectrogram(grid, d)
    return CycleResult(grid, y, d, surges, st, sf, sp, frac)


def summarise(res: CycleResult, onset_s: float, conclusion_s: float,
              sleep_hours: float) -> dict:
    """Heart-rate statistics and the cyclic-variation index over the sleep period."""
    if res.grid_t.size == 0:
        return {"hr_samples": 0}
    inside = (res.grid_t >= onset_s) & (res.grid_t <= conclusion_s)
    y = res.hr[inside & np.isfinite(res.hr)]
    if y.size == 0:
        y = res.hr[np.isfinite(res.hr)]
    cyc = [s for s in res.surges if s.cyclic and onset_s <= s.peak_s <= conclusion_s]
    allsurge = [s for s in res.surges if onset_s <= s.peak_s <= conclusion_s]
    fin = res.cyclic_fraction[np.isfinite(res.cyclic_fraction)]
    return {
        "hr_mean_bpm": round(float(np.mean(y)), 1),
        "hr_min_bpm": round(float(np.min(y)), 1),
        "hr_p10_bpm": round(float(np.percentile(y, 10)), 1),
        "hr_max_bpm": round(float(np.max(y)), 1),
        "surges": len(allsurge),
        "cyclic_surges": len(cyc),
        "cvhr_index_per_h": round(len(cyc) / sleep_hours, 1) if sleep_hours > 0 else 0.0,
        "mean_surge_bpm": round(float(np.mean([s.rise_bpm for s in cyc])), 1) if cyc else 0.0,
        "cyclic_band_power_median": round(float(np.median(fin)), 3) if fin.size else None,
    }
