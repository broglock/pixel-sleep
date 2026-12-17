"""Cardiopulmonary coupling.

Reimplementation of the method published by Thomas and colleagues (Sleep 2005,
28:1151). For each window the coherence and the cross-spectral power of the
heart-period series and the respiration series are multiplied, giving a
coupling spectrum. Where that coupling concentrates decides how the window is
classified:

    HFC   0.1 to 0.4 Hz     stable NREM, high vagal tone, regular breathing
    LFC   0.01 to 0.1 Hz    unstable NREM, cyclic variation in heart rate
    VLFC  0.0039 to 0.01 Hz REM and wake

Elevated low-frequency coupling that is also narrow in bandwidth marks periodic
breathing, so e-LFC narrow band is the part of the spectrum that corresponds to
sleep-disordered breathing, and e-LFC broad band to fragmentation and REM.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import signal

FS = 2.0                      # series sampling rate, Hz
WINDOW_SAMPLES = 1024         # 512 s per window
STEP_SAMPLES = 256            # 128 s hop, 75 percent overlap
NPERSEG = 512                 # sub-window, gives 0.0039 Hz resolution

VLFC_BAND = (0.0039, 0.01)
LFC_BAND = (0.01, 0.1)
HFC_BAND = (0.1, 0.4)

# Fraction of low-band coupling that has to sit within two frequency bins of
# the peak before the band counts as a narrow line rather than a smear.
#
# This threshold is the one number here that has not been validated against a
# reference. On synthetic nights it separates cleanly: a fixed apnoea cycle
# concentrates about 0.98 of the band, a wandering instability about 0.90, and
# regular stable sleep or REM about 0.45. Real recordings will not be as tidy.
# The concentration value is kept per window in the result, so a night can be
# rescored at a different threshold without recomputing the spectra.
NARROW_BAND_CONCENTRATION = 0.95
NARROW_BAND_BINS = 2

STABLE, UNSTABLE, REM_WAKE, UNSCORED = 1, 2, 3, 0
LABELS = {STABLE: "stable NREM", UNSTABLE: "unstable NREM",
          REM_WAKE: "REM or wake", UNSCORED: "unscored"}


@dataclass
class CpcResult:
    t: np.ndarray             # window centre times, seconds
    freq: np.ndarray          # frequency axis
    coupling: np.ndarray      # (n_windows, n_freq)
    vlfc: np.ndarray
    lfc: np.ndarray
    hfc: np.ndarray
    elfc_narrow: np.ndarray   # bool per window
    elfc_broad: np.ndarray    # bool per window
    lfc_concentration: np.ndarray  # fraction of LFC power near its peak
    stage: np.ndarray         # STABLE / UNSTABLE / REM_WAKE / UNSCORED
    usable: np.ndarray        # bool per window

    @property
    def window_s(self) -> float:
        return WINDOW_SAMPLES / FS


def _coupling_spectrum(x: np.ndarray, y: np.ndarray
                       ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Coherence, cross power and their product for one window."""
    nperseg = min(NPERSEG, x.size)
    noverlap = nperseg // 2
    kw = dict(fs=FS, nperseg=nperseg, noverlap=noverlap,
              window="hann", detrend="linear")

    f, pxy = signal.csd(x, y, **kw)
    _, pxx = signal.welch(x, **kw)
    _, pyy = signal.welch(y, **kw)

    denom = pxx * pyy
    with np.errstate(divide="ignore", invalid="ignore"):
        coh = np.where(denom > 0, np.abs(pxy) ** 2 / denom, 0.0)
    coh = np.clip(np.nan_to_num(coh), 0.0, 1.0)
    cross = np.abs(pxy)
    return f, coh, coh * cross


def _band_peak(f: np.ndarray, spec: np.ndarray, band: tuple[float, float]
               ) -> tuple[float, float, float]:
    """Peak coupling in a band, its frequency, and the band's integrated power."""
    sel = (f >= band[0]) & (f < band[1])
    if not sel.any():
        return 0.0, 0.0, 0.0
    vals = spec[sel]
    freqs = f[sel]
    i = int(np.argmax(vals))
    df = float(np.median(np.diff(f))) if f.size > 1 else 1.0
    return float(vals[i]), float(freqs[i]), float(vals.sum() * df)


def _concentration(f: np.ndarray, spec: np.ndarray, peak_f: float,
                   band: tuple[float, float]) -> float:
    """Fraction of a band's coupling lying within a few bins of its peak.

    Periodic breathing produces a sharp line in the low-frequency band because
    the cycle length barely varies. Fragmentation from other causes spreads the
    same power across the band, so concentration is what separates them.
    """
    sel = (f >= band[0]) & (f < band[1])
    if not sel.any():
        return 0.0
    total = spec[sel].sum()
    if total <= 0:
        return 0.0
    df = float(np.median(np.diff(f))) if f.size > 1 else 1.0
    near = sel & (np.abs(f - peak_f) <= NARROW_BAND_BINS * df)
    return float(spec[near].sum() / total)


def analyse(t: np.ndarray, period: np.ndarray, resp: np.ndarray,
            bad: np.ndarray | None = None,
            narrow_threshold: float = NARROW_BAND_CONCENTRATION) -> CpcResult:
    """Run CPC over the whole night.

    period and resp must already be on a uniform FS grid, as produced by
    beats.series_for_cpc.
    """
    n = min(period.size, resp.size, t.size)
    if n < WINDOW_SAMPLES:
        empty = np.empty(0)
        return CpcResult(empty, empty, np.empty((0, 0)), empty, empty, empty,
                         np.empty(0, bool), np.empty(0, bool), empty,
                         np.empty(0, int), np.empty(0, bool))

    period, resp, t = period[:n], resp[:n], t[:n]
    bad = np.zeros(n, dtype=bool) if bad is None else bad[:n]

    starts = range(0, n - WINDOW_SAMPLES + 1, STEP_SAMPLES)
    centres, specs = [], []
    vlfc_p, lfc_p, hfc_p = [], [], []
    nb, bb, conc, usable = [], [], [], []
    freq = None

    for s in starts:
        e = s + WINDOW_SAMPLES
        xp = period[s:e]
        xr = resp[s:e]
        centres.append(float(t[s + WINDOW_SAMPLES // 2]))

        # A window with too much motion or too few surviving beats gets a
        # spectrum but is not scored, so gaps stay visible instead of being
        # quietly filled with a plausible stage.
        frac_bad = float(bad[s:e].mean())
        ok = frac_bad < 0.30 and np.std(xp) > 1e-6 and np.std(xr) > 1e-6
        usable.append(ok)

        if not ok:
            if freq is not None:
                specs.append(np.zeros_like(freq))
            else:
                specs.append(None)
            vlfc_p.append(0.0)
            lfc_p.append(0.0)
            hfc_p.append(0.0)
            nb.append(False)
            bb.append(False)
            conc.append(0.0)
            continue

        f, _, spec = _coupling_spectrum(xp, xr)
        if freq is None:
            freq = f
            specs = [np.zeros_like(freq) if s_ is None else s_ for s_ in specs]
        specs.append(spec)

        v, _, _ = _band_peak(f, spec, VLFC_BAND)
        lp, lf, _ = _band_peak(f, spec, LFC_BAND)
        hp, _, _ = _band_peak(f, spec, HFC_BAND)
        vlfc_p.append(v)
        lfc_p.append(lp)
        hfc_p.append(hp)

        # Elevated LFC: the low band dominates this window's coupling.
        elevated = lp > hp and lp > v
        c = _concentration(f, spec, lf, LFC_BAND)
        narrow = elevated and c >= narrow_threshold
        conc.append(c)
        nb.append(narrow)
        bb.append(elevated and not narrow)

    if freq is None:
        freq = np.empty(0)
        coupling = np.empty((len(centres), 0))
    else:
        coupling = np.vstack([
            s_ if s_ is not None and s_.size == freq.size else np.zeros_like(freq)
            for s_ in specs
        ])

    vlfc_a = np.asarray(vlfc_p)
    lfc_a = np.asarray(lfc_p)
    hfc_a = np.asarray(hfc_p)
    usable_a = np.asarray(usable, dtype=bool)

    stage = np.full(len(centres), UNSCORED, dtype=int)
    for i in range(len(centres)):
        if not usable_a[i]:
            continue
        peaks = (vlfc_a[i], lfc_a[i], hfc_a[i])
        if max(peaks) <= 0:
            continue
        k = int(np.argmax(peaks))
        stage[i] = (REM_WAKE, UNSTABLE, STABLE)[k]

    return CpcResult(
        t=np.asarray(centres), freq=freq, coupling=coupling,
        vlfc=vlfc_a, lfc=lfc_a, hfc=hfc_a,
        elfc_narrow=np.asarray(nb, dtype=bool),
        elfc_broad=np.asarray(bb, dtype=bool),
        lfc_concentration=np.asarray(conc),
        stage=stage, usable=usable_a,
    )


def summarise(res: CpcResult, sleep_hours: float) -> dict:
    """Percentages and indices derived from the staged windows."""
    scored = res.stage != UNSCORED
    n = int(scored.sum())
    if n == 0:
        return {"scored_windows": 0}

    def pct(mask: np.ndarray) -> float:
        return round(100.0 * float((mask & scored).sum()) / n, 1)

    stable = pct(res.stage == STABLE)
    unstable = pct(res.stage == UNSTABLE)
    rem_wake = pct(res.stage == REM_WAKE)

    # Fragmentation: how often the stage changes per hour of scored time.
    seq = res.stage[scored]
    transitions = int((np.diff(seq) != 0).sum())
    scored_hours = n * (STEP_SAMPLES / FS) / 3600.0
    frag = round(transitions / scored_hours, 1) if scored_hours > 0 else 0.0

    nb_pct = pct(res.elfc_narrow)
    bb_pct = pct(res.elfc_broad)

    # Narrow-band windows per hour of sleep. This is the closest thing here to a
    # breathing-event rate, and it is NOT an apnoea-hypopnoea index: a window is
    # 512 s and may contain many events, so the two are not on the same scale.
    nb_hours = float(res.elfc_narrow[scored].sum()) * (STEP_SAMPLES / FS) / 3600.0
    nb_per_h = round(nb_hours / sleep_hours * 60.0, 1) if sleep_hours > 0 else 0.0

    return {
        "scored_windows": n,
        "stable_nrem_pct": stable,
        "unstable_nrem_pct": unstable,
        "rem_wake_pct": rem_wake,
        "elfc_narrow_pct": nb_pct,
        "elfc_broad_pct": bb_pct,
        "fragmentation_per_hour": frag,
        "narrow_band_minutes_per_hour": nb_per_h,
        "sleep_quality_index": sleep_quality_index(stable, sleep_hours, frag),
    }


def sleep_quality_index(stable_pct: float, sleep_hours: float,
                        frag_per_hour: float) -> int:
    """A transparent stand-in for the published composite index.

    SleepImage's SQI is proprietary. What is documented about it is that it is
    weighted heavily by stable NREM and also takes in sleep duration and
    fragmentation, so this uses those three with explicit weights. It is not
    SleepImage's SQI and the numbers are not interchangeable with theirs.
    """
    duration_term = min(sleep_hours / 7.5, 1.0) * 100.0
    frag_term = max(0.0, 100.0 - frag_per_hour * 4.0)
    score = 0.60 * stable_pct + 0.25 * duration_term + 0.15 * frag_term
    return int(round(max(0.0, min(100.0, score))))
