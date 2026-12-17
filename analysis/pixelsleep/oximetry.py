"""SpO2 from the raw red and infrared PPG slots, and the oximetry indices.

Pulse oximetry compares how much the red and infrared signals pulsate relative
to their own steady level. The ratio of those two ratios tracks saturation:

    R     = (AC_red / DC_red) / (AC_ir / DC_ir)
    SpO2  = a - b * R

a and b are device constants. Without a calibration against a reference
oximeter the literature defaults of a=110 and b=25 give a curve of the right
shape but an offset that can easily be several percent, so absolute values are
not trustworthy until calibrated. Relative changes, which is what desaturation
indices are built from, survive an uncalibrated offset far better.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import signal as sp_signal

from .beats import bandpass


@dataclass
class Spo2Series:
    t: np.ndarray
    spo2: np.ndarray
    ratio: np.ndarray
    perfusion_red: np.ndarray
    perfusion_ir: np.ndarray
    valid: np.ndarray


@dataclass
class Desaturation:
    start_s: float
    nadir_s: float
    end_s: float
    baseline: float
    nadir: float

    @property
    def depth(self) -> float:
        return self.baseline - self.nadir

    @property
    def duration_s(self) -> float:
        return self.end_s - self.start_s


def compute_spo2(t: np.ndarray, red: np.ndarray, ir: np.ndarray, fs: float,
                 cal_a: float = 110.0, cal_b: float = 25.0,
                 window_s: float = 4.0, min_perfusion: float = 0.02
                 ) -> Spo2Series:
    """Ratio of ratios in short windows, then a median filter."""
    red = np.nan_to_num(np.asarray(red, dtype=np.float64))
    ir = np.nan_to_num(np.asarray(ir, dtype=np.float64))
    n = min(red.size, ir.size, t.size)
    if n < int(fs * window_s * 4):
        e = np.empty(0)
        return Spo2Series(e, e, e, e, e, np.empty(0, bool))

    red, ir, t = red[:n], ir[:n], t[:n]
    ac_red = bandpass(red, fs, 0.5, 4.0)
    ac_ir = bandpass(ir, fs, 0.5, 4.0)

    step = int(fs * window_s)
    n_win = n // step
    centres = np.empty(n_win)
    ratio = np.empty(n_win)
    pi_r = np.empty(n_win)
    pi_i = np.empty(n_win)

    for k in range(n_win):
        s, e = k * step, (k + 1) * step
        centres[k] = t[s] + window_s / 2.0
        dc_r = red[s:e].mean()
        dc_i = ir[s:e].mean()
        a_r = ac_red[s:e].std()
        a_i = ac_ir[s:e].std()
        pr = a_r / abs(dc_r) if abs(dc_r) > 1e-9 else 0.0
        pi_ = a_i / abs(dc_i) if abs(dc_i) > 1e-9 else 0.0
        pi_r[k] = pr
        pi_i[k] = pi_
        ratio[k] = pr / pi_ if pi_ > 1e-12 else np.nan

    valid = (
        np.isfinite(ratio)
        & (pi_r > min_perfusion / 100.0)
        & (pi_i > min_perfusion / 100.0)
        & (ratio > 0.3)
        & (ratio < 3.0)
    )

    spo2 = np.full(n_win, np.nan)
    spo2[valid] = cal_a - cal_b * ratio[valid]
    spo2 = np.clip(spo2, 60.0, 100.0)

    # A 3-window median at 4 s per window smooths 12 s. Anything longer
    # removes the desaturations it is supposed to preserve: scoring calls an
    # event at 10 s, so the filter has to stay well under that.
    if valid.sum() > 3:
        filled = spo2.copy()
        idx = np.arange(n_win)
        filled[~valid] = np.interp(idx[~valid], idx[valid], spo2[valid])
        spo2 = sp_signal.medfilt(filled, 3)
        spo2[~valid] = np.nan

    return Spo2Series(centres, spo2, ratio, pi_r, pi_i, valid)


def calibrate(ratio_values: np.ndarray, reference_spo2: float,
              cal_b: float = 25.0) -> tuple[float, float]:
    """One-point calibration: solve for a, holding the slope b fixed.

    A single reference reading cannot determine both coefficients. Holding b at
    its nominal value and fitting the intercept corrects the offset, which is
    the larger of the two errors on an uncalibrated device.
    """
    r = np.nanmedian(ratio_values)
    if not np.isfinite(r):
        raise ValueError("no usable ratio samples for calibration")
    return float(reference_spo2 + cal_b * r), float(cal_b)


def _rolling_baseline(spo2: np.ndarray, win: int) -> np.ndarray:
    """Pre-event baseline as the rolling maximum over the preceding window.

    AASM scoring takes the desaturation from the saturation immediately before
    the event, so a trailing maximum matches the definition more closely than a
    centred mean would.
    """
    out = np.full(spo2.size, np.nan)
    for i in range(spo2.size):
        s = max(0, i - win)
        seg = spo2[s : i + 1]
        seg = seg[np.isfinite(seg)]
        if seg.size:
            out[i] = np.percentile(seg, 95)
    return out


def find_desaturations(series: Spo2Series, threshold: float = 3.0,
                       min_duration_s: float = 10.0,
                       baseline_window_s: float = 120.0) -> list[Desaturation]:
    """Drops of at least `threshold` percent below the pre-event baseline."""
    spo2 = series.spo2
    t = series.t
    if spo2.size < 8:
        return []
    dt = float(np.median(np.diff(t))) if t.size > 1 else 4.0
    base = _rolling_baseline(spo2, int(baseline_window_s / dt))

    below = np.isfinite(spo2) & np.isfinite(base) & ((base - spo2) >= threshold)
    events: list[Desaturation] = []
    i = 0
    while i < below.size:
        if not below[i]:
            i += 1
            continue
        j = i
        while j + 1 < below.size and below[j + 1]:
            j += 1
        seg = spo2[i : j + 1]
        if (t[j] - t[i]) >= min_duration_s and np.isfinite(seg).any():
            k = i + int(np.nanargmin(seg))
            events.append(Desaturation(
                start_s=float(t[i]), nadir_s=float(t[k]), end_s=float(t[j]),
                baseline=float(np.nanmax(base[i : j + 1])),
                nadir=float(np.nanmin(seg)),
            ))
        i = j + 1
    return events


def hypoxic_burden(events: list[Desaturation], series: Spo2Series,
                   sleep_hours: float) -> float:
    """Area below the pre-event baseline, in percent-minutes per hour of sleep.

    Follows the published definition: the burden is the integral of the
    desaturation curve rather than a count of events, which is why two nights
    with the same index can carry very different burden.
    """
    if not events or sleep_hours <= 0 or series.t.size < 2:
        return 0.0
    dt = float(np.median(np.diff(series.t)))
    total_pct_s = 0.0
    for ev in events:
        sel = (series.t >= ev.start_s) & (series.t <= ev.end_s)
        seg = series.spo2[sel]
        seg = seg[np.isfinite(seg)]
        if seg.size:
            total_pct_s += float(np.sum(np.maximum(ev.baseline - seg, 0.0)) * dt)
    return round(total_pct_s / 60.0 / sleep_hours, 1)


def summarise(series: Spo2Series, sleep_hours: float) -> dict:
    """Saturation statistics and the desaturation indices."""
    s = series.spo2[np.isfinite(series.spo2)]
    if s.size == 0:
        return {"spo2_samples": 0}

    d3 = find_desaturations(series, 3.0)
    d4 = find_desaturations(series, 4.0)
    dt = float(np.median(np.diff(series.t))) if series.t.size > 1 else 4.0
    minutes = s.size * dt / 60.0

    def below(limit: float) -> dict:
        m = float((s < limit).sum()) * dt / 60.0
        return {"minutes": round(m, 1),
                "pct": round(100.0 * m / minutes, 1) if minutes else 0.0}

    return {
        "spo2_samples": int(s.size),
        "spo2_mean": round(float(s.mean()), 1),
        "spo2_median": round(float(np.median(s)), 1),
        "spo2_min": round(float(s.min()), 1),
        "spo2_max": round(float(s.max()), 1),
        "spo2_p5": round(float(np.percentile(s, 5)), 1),
        "odi3": round(len(d3) / sleep_hours, 1) if sleep_hours > 0 else 0.0,
        "odi4": round(len(d4) / sleep_hours, 1) if sleep_hours > 0 else 0.0,
        "desat_events_3pct": len(d3),
        "desat_events_4pct": len(d4),
        "time_below_90": below(90.0),
        "time_below_88": below(88.0),
        "time_below_80": below(80.0),
        "hypoxic_burden_pct_min_per_h": hypoxic_burden(d3, series, sleep_hours),
    }
