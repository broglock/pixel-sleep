#!/usr/bin/env python3
"""Check the analysis against a synthetic night whose answer is known.

Compares the stage the pipeline assigns in each window against the segment the
generator placed that window in, and reports how the narrow-band test behaved.

    python tools/validate.py data/synthetic-night
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "analysis"))

from pixelsleep import beats, channels, cpc, session, sleepwake

EXPECTED = {
    "stable NREM": cpc.STABLE,
    "periodic": cpc.UNSTABLE,
    "unstable NREM": cpc.UNSTABLE,
    "REM": cpc.REM_WAKE,
    "wake": cpc.REM_WAKE,
}


def main() -> int:
    sess = session.load(sys.argv[1] if len(sys.argv) > 1 else "data/synthetic-night")
    truth = sess.meta.get("synthetic_truth")
    if not truth:
        print("not a synthetic session", file=sys.stderr)
        return 1

    ppg = sess.stream("ppg")
    accel = sess.stream("accel")
    fs = ppg.rate_hz
    stats = channels.profile(ppg.values, fs)
    guess = channels.identify(stats)

    ok_slots = (guess["red"] == truth["slot_red"]
                and guess["ir"] == truth["slot_ir"]
                and guess["green"] == truth["slot_green"])
    print(f"slot identification: {'PASS' if ok_slots else 'FAIL'} "
          f"(got red={guess['red']} ir={guess['ir']} green={guess['green']}, "
          f"expected red={truth['slot_red']} ir={truth['slot_ir']} "
          f"green={truth['slot_green']})")

    bs = beats.detect_beats(ppg.values[:, truth["slot_green"]], fs)
    moving = beats.motion_mask(accel.t, accel.values, bs.t_ibi)
    t_grid, hp, resp = beats.series_for_cpc(bs, cpc.FS, keep=~moving)
    bad = np.interp(t_grid, bs.t_ibi, moving.astype(float)) > 0.5
    res = cpc.analyse(t_grid, hp, resp, bad=bad)

    print(f"\nwindows {res.t.size}, scored {int((res.stage != cpc.UNSCORED).sum())}")
    print(f"\n{'segment':<16}{'n':>4}  {'recovered stages':<34}{'narrow':>7}  match")
    print("-" * 74)

    total, correct = 0, 0
    for seg in truth["segments"]:
        sel = (res.t >= seg["start_s"]) & (res.t < seg["end_s"])
        if not sel.any():
            continue
        stages = res.stage[sel]
        want = EXPECTED[seg["name"]]
        counts = Counter(stages.tolist())
        desc = "  ".join(
            f"{cpc.LABELS[k].split()[0]}:{v}" for k, v in sorted(counts.items())
        )
        nb = int(res.elfc_narrow[sel].sum())
        hit = int((stages == want).sum())
        total += int(sel.sum())
        correct += hit
        print(f"{seg['name']:<16}{int(sel.sum()):>4}  {desc:<34}{nb:>7}  "
              f"{100.0 * hit / sel.sum():.0f}%")

    print("-" * 74)
    print(f"overall agreement with the generator: {100.0 * correct / total:.0f}% "
          f"of {total} windows")

    nb_in_periodic = sum(
        int(res.elfc_narrow[(res.t >= s["start_s"]) & (res.t < s["end_s"])].sum())
        for s in truth["segments"] if s["name"] == "periodic"
    )
    nb_elsewhere = sum(
        int(res.elfc_narrow[(res.t >= s["start_s"]) & (res.t < s["end_s"])].sum())
        for s in truth["segments"] if s["name"] != "periodic"
    )
    print(f"narrow-band windows: {nb_in_periodic} inside the periodic segment, "
          f"{nb_elsewhere} outside it")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
