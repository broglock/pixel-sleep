#!/usr/bin/env python3
"""Analyse one night recorded by the Pixel Sleep watch app.

    python analyze.py ../data/20261217-230145 --out ../reports

Writes a PNG, a self-contained HTML report and a JSON metrics file.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pixelsleep import (beats, channels, cpc, oximetry, report, session,
                        sleepwake, takeout)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("session", help="session directory containing session.json")
    ap.add_argument("--out", default="../reports", help="output directory")
    ap.add_argument("--red", type=int, default=None, help="override red slot")
    ap.add_argument("--ir", type=int, default=None, help="override infrared slot")
    ap.add_argument("--green", type=int, default=None, help="override green slot")
    ap.add_argument("--cal-a", type=float, default=110.0, help="intercept a")
    ap.add_argument("--cal-b", type=float, default=25.0, help="slope b")
    ap.add_argument("--channels-only", action="store_true",
                    help="print the slot profile and stop")
    ap.add_argument("--takeout", default=None,
                    help="directory of Google Takeout sleep CSVs to compare against")
    ap.add_argument("--narrow-threshold", type=float,
                    default=cpc.NARROW_BAND_CONCENTRATION,
                    help="spectral concentration above which low-frequency "
                         "coupling counts as a narrow band")
    args = ap.parse_args()

    sess = session.load(args.session)
    print(session.describe(sess))
    notes: list[str] = []

    ppg = sess.stream("ppg")
    accel = sess.stream("accel")
    if ppg is None or ppg.values.size == 0:
        print("\nNo PPG stream in this session. Nothing to analyse.", file=sys.stderr)
        return 1

    fs = ppg.rate_hz
    print(f"\nPPG {ppg.n_channels} slots at {fs:.1f} Hz")

    stats = channels.profile(ppg.values, fs)
    print("\n" + channels.table(stats))
    guess = channels.identify(stats)
    print(f"\nidentified: red={guess['red']} ir={guess['ir']} "
          f"green={guess['green']} ({guess['confidence']})")
    if args.channels_only:
        return 0

    red_i = args.red if args.red is not None else guess["red"]
    ir_i = args.ir if args.ir is not None else guess["ir"]
    green_i = args.green if args.green is not None else guess["green"]
    if guess["confidence"] != "good" and args.red is None:
        notes.append(
            f"Slot identification was rated {guess['confidence']}. Re-run with "
            "--red and --ir if the saturation trace looks wrong."
        )

    # Sleep period from movement.
    if accel is not None and accel.values.size:
        ep_t, counts = sleepwake.activity_counts(accel.t, accel.values)
        period = sleepwake.score(ep_t, counts)
    else:
        period = sleepwake.SleepPeriod(float(ppg.t[0]), float(ppg.t[-1]),
                                       np.empty(0), np.empty(0, bool))
        notes.append("No accelerometer stream, so sleep onset and conclusion "
                     "fall back to the recording boundaries.")
    sleep_h = period.total_sleep_h or period.duration_h or (ppg.t[-1] - ppg.t[0]) / 3600.0
    print(f"\nsleep {period.onset_s/3600:.2f} h to {period.conclusion_s/3600:.2f} h, "
          f"TST {period.total_sleep_h:.2f} h")

    # Beats from the best pulsatile slot.
    beat_slot = green_i if green_i >= 0 else int(np.argmax([s.perfusion_index for s in stats]))
    bs = beats.detect_beats(ppg.values[:, beat_slot], fs)
    print(f"beats {bs.t_beat.size}, usable intervals {int(bs.valid.sum())}")
    if bs.t_beat.size < 100:
        print("Too few beats to analyse.", file=sys.stderr)
        return 1

    moving = (beats.motion_mask(accel.t, accel.values, bs.t_ibi)
              if accel is not None and accel.values.size
              else np.zeros(bs.t_ibi.size, bool))
    keep = ~moving

    t_grid, hp, resp = beats.series_for_cpc(bs, cpc.FS, keep=keep)
    if t_grid.size < cpc.WINDOW_SAMPLES:
        print("Recording too short for a coupling window "
              f"({cpc.WINDOW_SAMPLES / cpc.FS / 60:.0f} minutes needed).",
              file=sys.stderr)
        return 1

    # Flag windows where the wrist was moving.
    bad_grid = (np.interp(t_grid, bs.t_ibi, moving.astype(float)) > 0.5
                if moving.any() else np.zeros(t_grid.size, bool))
    res = cpc.analyse(t_grid, hp, resp, bad=bad_grid,
                      narrow_threshold=args.narrow_threshold)
    cpc_metrics = cpc.summarise(res, sleep_h)
    print(f"coupling windows {res.t.size}, scored {cpc_metrics.get('scored_windows', 0)}")

    # Saturation.
    if red_i >= 0 and ir_i >= 0:
        spo2 = oximetry.compute_spo2(ppg.t, ppg.values[:, red_i], ppg.values[:, ir_i],
                                     fs, args.cal_a, args.cal_b)
        ox_metrics = oximetry.summarise(spo2, sleep_h)
        events = oximetry.find_desaturations(spo2, 3.0)
        if args.cal_a == 110.0 and args.cal_b == 25.0:
            notes.append("SpO2 uses the uncalibrated default coefficients "
                         "a=110 b=25. Absolute values carry an unknown offset; "
                         "the desaturation indices are more reliable than the "
                         "mean. Calibrate against a fingertip oximeter and pass "
                         "--cal-a to fix the offset.")
    else:
        spo2, events, ox_metrics = None, [], {"spo2_samples": 0}
        notes.append("Red and infrared slots could not be identified, so no "
                     "saturation was computed. Run with --channels-only to "
                     "inspect the slot profile.")

    sleep_metrics = {
        "sleep_onset_h": round(period.onset_s / 3600.0, 2),
        "sleep_conclusion_h": round(period.conclusion_s / 3600.0, 2),
        "time_in_bed_h": round(period.duration_h, 2),
        "total_sleep_time_h": round(period.total_sleep_h, 2),
        "sleep_efficiency_pct": period.efficiency_pct,
        "waso_min": period.waso_min,
    }
    signal_metrics = {
        "ppg_slots": ppg.n_channels,
        "ppg_rate_hz": round(fs, 1),
        "slot_red": red_i,
        "slot_ir": ir_i,
        "slot_green": green_i,
        "slot_confidence": guess["confidence"],
        "beats_detected": int(bs.t_beat.size),
        "intervals_usable_pct": round(100.0 * float(bs.valid.mean()), 1),
        "windows_unscored_pct": round(
            100.0 * float((res.stage == cpc.UNSCORED).mean()), 1) if res.stage.size else 0.0,
    }
    metrics = {"session": sess.meta.get("session_id", Path(args.session).name),
               "sleep": sleep_metrics, "cpc": cpc_metrics,
               "oximetry": ox_metrics, "signal": signal_metrics}

    # Optional second opinion from Google's own staging.
    google_track = None
    if args.takeout:
        sessions = takeout.load(args.takeout)
        matched = takeout.match(sessions, sess.start_wall_ms,
                                sess.duration_s or (ppg.t[-1] - ppg.t[0]))
        if matched is None:
            notes.append(f"No Takeout session overlapped this recording "
                         f"({len(sessions)} sessions were loaded).")
        else:
            google_track = takeout.stage_track(matched, sess.start_wall_ms, res.t)
            metrics["google"] = {
                "sleep_id": matched.sleep_id,
                "sleep_type": matched.sleep_type,
                "algorithm_version": matched.algorithm_version,
                "minutes_asleep": matched.minutes_asleep,
                "minutes_awake": matched.minutes_awake,
                **(matched.score or {}),
                **takeout.compare(google_track, res.stage, cpc.STABLE,
                                  cpc.UNSTABLE, cpc.REM_WAKE, cpc.UNSCORED),
            }
            print(f"matched Takeout session {matched.sleep_id} "
                  f"({matched.sleep_type}, {matched.minutes_asleep} min asleep)")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stem = metrics["session"]
    png = report.figure(res, spo2, period, events, sess.start_wall_ms,
                        out / f"{stem}.png", google_track=google_track)
    report.write_json(out / f"{stem}.json", metrics)
    html = report.html_report(out / f"{stem}.html", png, metrics, sess.meta, notes)

    print(f"\nwrote {png}\nwrote {html}")
    print("\n--- summary ---")
    for group in ("sleep", "cpc", "oximetry", "google"):
        if group not in metrics:
            continue
        for k, v in metrics[group].items():
            print(f"  {k:<34} {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
