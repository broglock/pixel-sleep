#!/usr/bin/env python3
"""Generate a synthetic session in the format the watch app writes.

Useful for checking the analysis end to end without waiting for a night of
real data, and for seeing what each sleep state is supposed to look like in the
spectrogram. The night is built from labelled segments, so the output is a
known answer to compare the pipeline against.

    python tools/make_synthetic.py ../data/synthetic-night --hours 3
"""

from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path

import numpy as np

FS_PPG = 100.0
FS_ACCEL = 25.0
N_SLOTS = 16
SLOT_RED, SLOT_IR, SLOT_GREEN = 3, 7, 11
DC = {SLOT_RED: 200_000.0, SLOT_IR: 400_000.0, SLOT_GREEN: 800_000.0}
PI_IR = 0.005
PI_GREEN = 0.015

# Columns: fraction of night, breathing Hz, RSA depth, slow-cycle Hz, slow
# depth, movement, SpO2 floor, breathing irregularity.
#
# Irregularity is what separates the states as far as coupling is concerned.
# Stable NREM breathes metronomically, so heart period and breathing effort stay
# coherent and the coupling sits high in the spectrum. REM and wake breathe
# erratically, which destroys that coherence and leaves coupling only at the
# very low frequencies. Periodic breathing is regular again, but at the cycle
# length of the apnoeas rather than at the breath.
SEGMENTS = [
    ("wake",          0.10, 0.28, 0.010, 0.000, 0.000, 0.500, 97.0, 1.60),
    ("stable NREM",   0.30, 0.25, 0.045, 0.000, 0.000, 0.004, 97.0, 0.02),
    ("periodic",      0.20, 0.24, 0.015, 0.025, 0.050, 0.010, 88.0, 0.25),
    ("unstable NREM", 0.20, 0.26, 0.020, 0.040, 0.030, 0.020, 95.0, 0.55),
    ("REM",           0.20, 0.30, 0.012, 0.004, 0.025, 0.008, 96.0, 1.20),
]


def segment_plan(total_s: float):
    out, t0 = [], 0.0
    for name, frac, *rest in SEGMENTS:
        dur = total_s * frac
        out.append((name, t0, t0 + dur, *rest))
        t0 += dur
    return out


def at(plan, t, idx, default):
    for row in plan:
        if row[1] <= t < row[2]:
            return row[3 + idx]
    return default


def breath_phase(t, fb, irregularity, rng, dt):
    """Breathing phase with a random walk on top, scaled by irregularity."""
    walk = np.cumsum(rng.normal(0.0, irregularity, t.size)) * dt
    return 2 * np.pi * fb * t + 2 * np.pi * walk


def build_beats(plan, total_s, rng):
    """Beat times from an instantaneous rate carrying RSA and a slow cycle."""
    dt = 0.01
    t = np.arange(0.0, total_s, dt)
    base = np.interp(t, [0, total_s], [62.0, 58.0])
    rsa = np.zeros_like(t)
    slow = np.zeros_like(t)
    for name, s, e, fb, rd, fs_, sd, mv, floor, irr in plan:
        m = (t >= s) & (t < e)
        rsa[m] = rd * np.sin(breath_phase(t[m], fb, irr, rng, dt))
        if fs_ > 0:
            if name == "periodic":
                # Apnoea cycles repeat with little variation, which is what
                # makes the low-frequency coupling a narrow line.
                slow[m] = sd * np.sin(2 * np.pi * fs_ * t[m])
            else:
                # Other instability wanders, so its coupling is broadband.
                jitter = np.cumsum(rng.normal(0, 0.30, m.sum())) * dt
                slow[m] = sd * np.sin(2 * np.pi * fs_ * t[m] + jitter)
    rate = base * (1.0 + rsa + slow) + rng.normal(0, 0.3, t.size)
    phase = np.cumsum(rate / 60.0) * dt
    n = int(phase[-1])
    return np.interp(np.arange(1, n + 1), phase, t)


def pulse_template(fs):
    """One cardiac cycle: systolic peak then a dicrotic shoulder."""
    n = int(0.9 * fs)
    x = np.linspace(0, 0.9, n)
    main = np.exp(-((x - 0.18) ** 2) / (2 * 0.055 ** 2))
    dicrotic = 0.32 * np.exp(-((x - 0.42) ** 2) / (2 * 0.075 ** 2))
    return main + dicrotic


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", help="session directory to create")
    ap.add_argument("--hours", type=float, default=3.0)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--no-ppg", action="store_true",
                    help="write heart rate and movement only, as a Pixel Watch on "
                         "current firmware delivers to third-party apps")
    ap.add_argument("--start", default=None,
                    help="UTC start time, e.g. 2025-12-26T18:12:30Z, so the "
                         "session lines up with a real Takeout night")
    args = ap.parse_args()

    rng = np.random.default_rng(args.seed)
    total_s = args.hours * 3600.0
    plan = segment_plan(total_s)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    beat_t = build_beats(plan, total_s, rng)
    tmpl = pulse_template(FS_PPG)
    n_ppg = int(total_s * FS_PPG)

    # Breathing-driven pulse amplitude, which is the respiration surrogate the
    # analysis recovers, plus the saturation curve the red slot has to encode.
    t_lo = np.arange(0.0, total_s, 0.25)
    amp_mod = np.ones(t_lo.size)
    spo2 = np.full(t_lo.size, 97.0)
    for name, s, e, fb, rd, fs_, sd, mv, floor, irr in plan:
        m = (t_lo >= s) & (t_lo < e)
        # Same phase as the RSA so the two series are genuinely coupled, with
        # the irregularity of the state applied to both.
        amp_mod[m] = 1.0 + 0.30 * np.sin(
            breath_phase(t_lo[m], fb, irr, rng, 0.25) + 0.6)
        if fs_ > 0:
            if name == "periodic":
                amp_mod[m] += 0.25 * np.sin(2 * np.pi * fs_ * t_lo[m])
            else:
                j = np.cumsum(rng.normal(0, 0.30, int(m.sum()))) * 0.25
                amp_mod[m] += 0.25 * np.sin(2 * np.pi * fs_ * t_lo[m] + j)
        if floor < 96.0:
            # Saturation tracks the slow cycle, lagging the effort that caused it.
            cyc = np.sin(2 * np.pi * (fs_ or 0.025) * t_lo[m] - 1.2)
            spo2[m] = 97.0 - (97.0 - floor) * np.clip(cyc, 0, 1)
        else:
            spo2[m] = floor
    spo2 += rng.normal(0, 0.25, spo2.size)

    beat_amp = np.interp(beat_t, t_lo, amp_mod)
    ratio_at = np.interp(beat_t, t_lo, (110.0 - spo2) / 25.0)

    if args.start:
        from datetime import datetime, timezone
        wall0 = int(datetime.strptime(args.start, "%Y-%m-%dT%H:%M:%SZ")
                    .replace(tzinfo=timezone.utc).timestamp() * 1000)
    else:
        wall0 = 1_766_000_000_000
    chunk = int(FS_PPG * 600)  # ten minutes per chunk

    # Heart rate as the watch's own sensor reports it: smoothed over roughly
    # ten seconds, rounded to whole bpm, one value every 1.92 s.
    ibi = np.diff(beat_t)
    inst = 60.0 / ibi
    t_hr = np.arange(2.0, total_s, 1.92)
    smooth = np.array([inst[(beat_t[1:] > x - 10) & (beat_t[1:] <= x)].mean()
                       if ((beat_t[1:] > x - 10) & (beat_t[1:] <= x)).any() else np.nan
                       for x in t_hr])
    with gzip.open(out / "hr.csv.gz", "wt", encoding="ascii") as fh:
        fh.write("# synthetic HeartRate | bpm\n")
        fh.write("ts_ns,accuracy,n,values\n")
        for x, v in zip(t_hr, smooth):
            if np.isfinite(v):
                fh.write(f"{int(x * 1e9)},3,1,{int(round(v))}\n")

    if args.no_ppg:
        n_ppg = 0

    with gzip.open(out / "ppg.csv.gz", "wt", encoding="ascii") as fh:
        fh.write("# synthetic AFE4950-style frame | slots 0-15\n")
        fh.write("ts_ns,accuracy,n,values\n")
        for start in range(0, n_ppg, chunk):
            stop = min(start + chunk, n_ppg)
            idx = np.arange(start, stop)
            t = idx / FS_PPG
            wave_g = np.zeros(t.size)
            wave_r = np.zeros(t.size)
            wave_i = np.zeros(t.size)
            lo = np.searchsorted(beat_t, t[0] - 1.0)
            hi = np.searchsorted(beat_t, t[-1] + 0.1)
            for b in range(lo, hi):
                off = int((beat_t[b] - t[0]) * FS_PPG)
                a, bnd = max(0, off), min(t.size, off + tmpl.size)
                if bnd <= a:
                    continue
                seg = tmpl[a - off : bnd - off]
                wave_g[a:bnd] += seg * beat_amp[b]
                wave_i[a:bnd] += seg * beat_amp[b]
                wave_r[a:bnd] += seg * beat_amp[b] * ratio_at[b]

            drift = 1.0 + 0.004 * np.sin(2 * np.pi * 0.003 * t)
            frame = np.zeros((t.size, N_SLOTS))
            frame[:, SLOT_GREEN] = DC[SLOT_GREEN] * drift * (1 + PI_GREEN * wave_g) \
                + rng.normal(0, 40, t.size)
            frame[:, SLOT_IR] = DC[SLOT_IR] * drift * (1 + PI_IR * wave_i) \
                + rng.normal(0, 30, t.size)
            frame[:, SLOT_RED] = DC[SLOT_RED] * drift * (1 + PI_IR * wave_r) \
                + rng.normal(0, 25, t.size)
            # Undriven slots sit near zero with converter noise, as on hardware.
            for s_ in range(N_SLOTS):
                if s_ not in DC:
                    frame[:, s_] = rng.normal(0, 3, t.size)

            ts = (idx * int(1e9 / FS_PPG)).astype(np.int64)
            rows = [
                f"{ts[k]},3,{N_SLOTS}," + " ".join(f"{v:.0f}" for v in frame[k])
                for k in range(t.size)
            ]
            fh.write("\n".join(rows) + "\n")

    n_acc = int(total_s * FS_ACCEL)
    with gzip.open(out / "accel.csv.gz", "wt", encoding="ascii") as fh:
        fh.write("# synthetic accelerometer | ax ay az m/s^2\n")
        fh.write("ts_ns,accuracy,n,values\n")
        t = np.arange(n_acc) / FS_ACCEL
        mv = np.array([at(plan, x, 4, 0.05) for x in t])
        ax = rng.normal(0, 0.02, n_acc) + mv * rng.normal(0, 1.0, n_acc)
        ay = rng.normal(0, 0.02, n_acc) + mv * rng.normal(0, 1.0, n_acc)
        az = 9.81 + rng.normal(0, 0.02, n_acc) + mv * rng.normal(0, 1.0, n_acc)
        ts = (np.arange(n_acc) * int(1e9 / FS_ACCEL)).astype(np.int64)
        fh.write("\n".join(
            f"{ts[k]},3,3,{ax[k]:.4f} {ay[k]:.4f} {az[k]:.4f}" for k in range(n_acc)
        ) + "\n")

    meta = {
        "session_id": out.name,
        "start_wall_ms": wall0,
        "wall_minus_elapsed_ms": 0,
        "timezone": "America/Winnipeg",
        "device_model": "synthetic",
        "android_sdk": 36,
        "duration_s": total_s,
        "ppg_channels": N_SLOTS,
        "synthetic_truth": {
            "slot_red": SLOT_RED, "slot_ir": SLOT_IR, "slot_green": SLOT_GREEN,
            "segments": [
                {"name": r[0], "start_s": round(r[1], 1), "end_s": round(r[2], 1),
                 "breathing_hz": r[3], "slow_cycle_hz": r[5], "spo2_floor": r[8],
                 "breathing_irregularity": r[9]}
                for r in plan
            ],
        },
    }
    (out / "session.json").write_text(json.dumps(meta, indent=2))
    print(f"wrote {out} ({sum(f.stat().st_size for f in out.iterdir()) / 1e6:.1f} MB)")
    for r in plan:
        print(f"  {r[0]:<15} {r[1]/60:6.1f} to {r[2]/60:6.1f} min   "
              f"breathing {r[3]} Hz  slow {r[5]} Hz  SpO2 floor {r[8]}  "
              f"irregularity {r[9]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
